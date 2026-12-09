//! One native route: read the request, pick the statement, run it, and write
//! the JSON that Django-Bolt would write.

use std::error::Error;
use std::fmt;
use std::sync::atomic::{AtomicBool, Ordering};

use bolt_native_abi::{RequestRef, Responder};
use bytes::BytesMut;
use deadpool_postgres::{Client, Pool};
use futures_util::{TryStreamExt, pin_mut};
use tokio_postgres::error::SqlState;
use tokio_postgres::types::{FromSql, IsNull, ToSql, Type, to_sql_checked};
use tokio_postgres::{Row, RowStream};

use crate::db;
use crate::json::{self, OutOfRange};
use crate::params::{Limits, Value, read_params};
use crate::spec::{ColumnKind, DatabaseSpec, ParamKind, ParamSpec, RouteSpec};

const JSON_HEADERS: &[(&[u8], &[u8])] = &[(b"content-type", b"application/json")];

// PostgreSQL type OIDs.
const BOOL: u32 = 16;
const INT8: u32 = 20;
const INT2: u32 = 21;
const INT4: u32 = 23;
const TEXT: u32 = 25;
const VARCHAR: u32 = 1043;
const DATE: u32 = 1082;
const TIMESTAMPTZ: u32 = 1184;
const UUID: u32 = 2950;

/// A complete response.
pub struct Reply {
    pub status: u16,
    pub body: Vec<u8>,
}

impl Reply {
    fn ok(body: Vec<u8>) -> Self {
        Reply { status: 200, body }
    }

    /// The bodies of Django-Bolt for these statuses, byte for byte.
    fn not_found() -> Self {
        Reply {
            status: 404,
            body: br#"{"detail":"Not Found"}"#.to_vec(),
        }
    }

    fn internal_error() -> Self {
        Reply {
            status: 500,
            body: br#"{"detail":"Internal Server Error"}"#.to_vec(),
        }
    }

    fn unprocessable(detail: &str) -> Self {
        let mut body = br#"{"detail":"#.to_vec();
        // Django-Bolt writes this string with serde_json too.
        serde_json::to_writer(&mut body, detail).expect("a write to a Vec cannot fail");
        body.push(b'}');
        Reply { status: 422, body }
    }

    pub fn send(self, responder: Responder) {
        responder.send(self.status, JSON_HEADERS, &self.body);
    }
}

/// Why a request ends in a 500. The cause goes to the log, never to the client.
#[derive(Debug)]
enum Failure {
    Pool(String),
    Database(tokio_postgres::Error),
    /// The database does not match what was described when the route was declared.
    Mismatch(String),
    OutOfRange,
}

impl fmt::Display for Failure {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Failure::Pool(message) | Failure::Mismatch(message) => f.write_str(message),
            Failure::Database(error) => match error.as_db_error() {
                Some(database) => write!(f, "{}: {}", database.code().code(), database.message()),
                None => write!(f, "{error}"),
            },
            Failure::OutOfRange => f.write_str("a date or a time is outside the years 1 to 9999"),
        }
    }
}

impl From<tokio_postgres::Error> for Failure {
    fn from(error: tokio_postgres::Error) -> Self {
        Failure::Database(error)
    }
}

impl From<OutOfRange> for Failure {
    fn from(_: OutOfRange) -> Self {
        Failure::OutOfRange
    }
}

/// A value of a request, in the type that PostgreSQL expects for its `$n`.
#[derive(Debug)]
enum Bound {
    Int2(i16),
    Int4(i32),
    Int8(i64),
    Text(String),
}

impl Bound {
    /// The same value in another type that PostgreSQL now expects, if it fits.
    ///
    /// After a migration widens a column, an old Django process binds the same
    /// value, and PostgreSQL reads it as the new type. This does the same.
    fn refit(&self, oid: u32) -> Option<Bound> {
        let value = match self {
            Bound::Int2(value) => i64::from(*value),
            Bound::Int4(value) => i64::from(*value),
            Bound::Int8(value) => *value,
            Bound::Text(text) => {
                return matches!(oid, TEXT | VARCHAR).then(|| Bound::Text(text.clone()));
            }
        };
        match oid {
            INT2 => i16::try_from(value).ok().map(Bound::Int2),
            INT4 => i32::try_from(value).ok().map(Bound::Int4),
            INT8 => Some(Bound::Int8(value)),
            _ => None,
        }
    }
}

impl ToSql for Bound {
    fn to_sql(
        &self,
        ty: &Type,
        out: &mut BytesMut,
    ) -> Result<IsNull, Box<dyn Error + Sync + Send>> {
        match self {
            Bound::Int2(value) => value.to_sql(ty, out),
            Bound::Int4(value) => value.to_sql(ty, out),
            Bound::Int8(value) => value.to_sql(ty, out),
            Bound::Text(value) => value.as_str().to_sql(ty, out),
        }
    }

    // `Case::bound` checks the type of each `$n` against the route specification.
    fn accepts(_: &Type) -> bool {
        true
    }

    to_sql_checked!();
}

/// The bytes of one column value, as PostgreSQL sent them in its binary format.
struct Raw<'a>(&'a [u8]);

impl<'a> FromSql<'a> for Raw<'a> {
    fn from_sql(_: &Type, raw: &'a [u8]) -> Result<Self, Box<dyn Error + Sync + Send>> {
        Ok(Raw(raw))
    }

    // `Route::check_columns` checks the type of each column against the route specification.
    fn accepts(_: &Type) -> bool {
        true
    }
}

struct Axis {
    param: usize,
    kind: ParamKind,
    /// The lower bound of each range after the first.
    cuts: Vec<i128>,
}

impl Axis {
    fn size(&self) -> usize {
        if self.kind == ParamKind::Bool {
            2
        } else {
            self.cuts.len() + 1
        }
    }

    /// The range that a value is in.
    fn index(&self, value: &Value) -> usize {
        match value {
            Value::Bool(value) => usize::from(*value),
            Value::Int(value) => self.cuts.partition_point(|cut| *cut <= i128::from(*value)),
            // Beyond 64 bits: below the first cut, or at or above the last one.
            Value::BigInt { negative: true } => 0,
            Value::BigInt { negative: false } => self.cuts.len(),
            Value::Str(_) => 0,
        }
    }
}

struct Bind {
    param: usize,
    oid: u32,
}

struct Case {
    sql: String,
    binds: Vec<Bind>,
    /// Set when preparing the statement again still gives a stale one: a
    /// pooler such as PgBouncer can keep one server-side statement for a query
    /// text, for every client. The statement is then sent unnamed.
    unnamed: AtomicBool,
}

impl Case {
    fn bound(&self, values: &[Value]) -> Result<Vec<Bound>, Failure> {
        self.binds
            .iter()
            .map(|bind| {
                let fits = match (&values[bind.param], bind.oid) {
                    (Value::Int(value), INT2) => i16::try_from(*value).ok().map(Bound::Int2),
                    (Value::Int(value), INT4) => i32::try_from(*value).ok().map(Bound::Int4),
                    (Value::Int(value), INT8) => Some(Bound::Int8(*value)),
                    (Value::Str(value), TEXT | VARCHAR) => Some(Bound::Text(value.clone())),
                    _ => None,
                };
                fits.ok_or_else(|| {
                    Failure::Mismatch(format!(
                        "parameter {} does not fit the type {}",
                        bind.param, bind.oid
                    ))
                })
            })
            .collect()
    }
}

struct Column {
    /// The JSON key and its colon, for example `"authorId":`.
    key: Vec<u8>,
    kind: ColumnKind,
    nullable: bool,
}

impl ColumnKind {
    fn reads(self, oid: u32) -> bool {
        match self {
            // A migration can change the width of an integer column. Its values
            // are the same integers in the JSON, as Django-Bolt writes them.
            ColumnKind::Int2 | ColumnKind::Int4 | ColumnKind::Int8 => {
                matches!(oid, INT2 | INT4 | INT8)
            }
            ColumnKind::Text => oid == TEXT || oid == VARCHAR,
            ColumnKind::Bool => oid == BOOL,
            ColumnKind::Date => oid == DATE,
            ColumnKind::Timestamptz => oid == TIMESTAMPTZ,
            ColumnKind::Uuid => oid == UUID,
        }
    }
}

fn write_value(out: &mut Vec<u8>, kind: ColumnKind, raw: &[u8]) -> Result<(), Failure> {
    let wrong_size = || Failure::Mismatch(format!("a {kind:?} value has {} bytes", raw.len()));
    match kind {
        // The width comes from the value, because a migration can change it.
        ColumnKind::Int2 | ColumnKind::Int4 | ColumnKind::Int8 => {
            json::write_int(out, read_int(raw).ok_or_else(wrong_size)?);
        }
        ColumnKind::Text => json::write_string(out, raw),
        ColumnKind::Bool => json::write_bool(out, raw != [0]),
        ColumnKind::Date => json::write_date(
            out,
            i32::from_be_bytes(raw.try_into().map_err(|_| wrong_size())?),
        )?,
        ColumnKind::Timestamptz => {
            json::write_timestamptz(
                out,
                i64::from_be_bytes(raw.try_into().map_err(|_| wrong_size())?),
            )?;
        }
        ColumnKind::Uuid => json::write_uuid(out, raw.try_into().map_err(|_| wrong_size())?),
    }
    Ok(())
}

/// An integer of any width, from the bytes that PostgreSQL sent.
fn read_int(raw: &[u8]) -> Option<i64> {
    match raw.len() {
        2 => Some(i16::from_be_bytes(raw.try_into().ok()?).into()),
        4 => Some(i32::from_be_bytes(raw.try_into().ok()?).into()),
        8 => Some(i64::from_be_bytes(raw.try_into().ok()?)),
        _ => None,
    }
}

/// Whether an error means that a prepared statement is out of date or gone.
///
/// PostgreSQL answers "cached plan must not change result type" (0A000) when
/// a migration changed a column under a prepared statement. A pooler that
/// moved the connection answers that the statement does not exist (26000).
fn stale(error: &tokio_postgres::Error) -> bool {
    error.code().is_some_and(|code| {
        *code == SqlState::FEATURE_NOT_SUPPORTED || *code == SqlState::INVALID_SQL_STATEMENT_NAME
    })
}

/// One route, built once from its specification and kept for the life of the process.
pub struct Route {
    name: String,
    many: bool,
    database: DatabaseSpec,
    pool_size: usize,
    worker_threads: usize,
    prepared_statements: bool,
    limits: Limits,
    params: Vec<ParamSpec>,
    defaults: Vec<Option<Value>>,
    axes: Vec<Axis>,
    cases: Vec<Option<Case>>,
    columns: Vec<Column>,
}

impl Route {
    /// Build a route. An error here is a mistake in the specification, so it stops startup.
    pub fn new(spec: RouteSpec) -> Result<Self, String> {
        let defaults = spec
            .params
            .iter()
            .map(default_of)
            .collect::<Result<Vec<_>, _>>()?;
        let axes = spec
            .axes
            .iter()
            .map(|axis| {
                if axis.param >= spec.params.len() {
                    return Err(format!(
                        "an axis names the parameter {}, which does not exist",
                        axis.param
                    ));
                }
                let cuts = axis
                    .cuts
                    .iter()
                    .map(|cut| {
                        cut.parse::<i128>()
                            .map_err(|_| format!("the cut {cut:?} is not an integer"))
                    })
                    .collect::<Result<Vec<_>, _>>()?;
                Ok(Axis {
                    param: axis.param,
                    kind: axis.kind,
                    cuts,
                })
            })
            .collect::<Result<Vec<_>, String>>()?;
        let expected_cases: usize = axes.iter().map(Axis::size).product();
        if spec.cases.len() != expected_cases {
            return Err(format!(
                "the route has {} cases, and its axes give {expected_cases}",
                spec.cases.len()
            ));
        }
        let cases = spec
            .cases
            .into_iter()
            .map(|case| {
                let Some(case) = case else { return Ok(None) };
                let binds = case
                    .binds
                    .iter()
                    .map(|bind| Bind {
                        param: bind.param,
                        oid: bind.oid,
                    })
                    .collect::<Vec<_>>();
                if binds.iter().any(|bind| bind.param >= spec.params.len()) {
                    return Err("a statement binds a parameter that does not exist".to_owned());
                }
                Ok(Some(Case {
                    sql: case.sql,
                    binds,
                    unnamed: AtomicBool::new(false),
                }))
            })
            .collect::<Result<Vec<_>, String>>()?;
        let columns = spec
            .columns
            .into_iter()
            .map(|column| {
                let mut key = column.key.into_bytes();
                key.push(b':');
                Column {
                    key,
                    kind: column.kind,
                    nullable: column.nullable,
                }
            })
            .collect();
        Ok(Route {
            name: spec.name,
            many: spec.many,
            database: spec.database,
            pool_size: spec.pool_size,
            worker_threads: spec.worker_threads,
            prepared_statements: spec.prepared_statements,
            limits: Limits {
                max_param_length: spec.max_param_length,
                max_int_digits: spec.max_int_digits,
            },
            params: spec.params,
            defaults,
            axes,
            cases,
            columns,
        })
    }

    pub fn name(&self) -> &str {
        &self.name
    }

    /// Serve one request. This runs on a thread of Django-Bolt and must not
    /// block, so the query runs on the runtime of the executor.
    pub fn handle(&'static self, request: RequestRef<'_>, responder: Responder) {
        let query = String::from_utf8_lossy(request.query());
        let read = read_params(
            &self.params,
            &self.defaults,
            &self.limits,
            |name| request.path_param(name.as_bytes()),
            &query,
        );
        let values = match read {
            Ok(values) => values,
            Err(refused) => return Reply::unprocessable(&refused.detail).send(responder),
        };
        let Some(case) = &self.cases[self.case_index(&values)] else {
            // Django knows that no row matches, and sends no query.
            return self.empty().send(responder);
        };
        let bound = match case.bound(&values) {
            Ok(bound) => bound,
            Err(failure) => return self.failed(&failure).send(responder),
        };
        db::runtime(self.worker_threads).spawn(async move {
            let reply = match self.run(case, bound).await {
                Ok(reply) => reply,
                Err(failure) => self.failed(&failure),
            };
            reply.send(responder);
        });
    }

    fn case_index(&self, values: &[Value]) -> usize {
        self.axes.iter().fold(0, |index, axis| {
            index * axis.size() + axis.index(&values[axis.param])
        })
    }

    fn empty(&self) -> Reply {
        if self.many {
            Reply::ok(b"[]".to_vec())
        } else {
            Reply::not_found()
        }
    }

    fn failed(&self, failure: &Failure) -> Reply {
        eprintln!("[quickset] ERROR: {}: {failure}", self.name);
        Reply::internal_error()
    }

    fn pool(&self) -> Result<Pool, Failure> {
        db::pool(&self.database, self.pool_size).map_err(Failure::Pool)
    }

    async fn run(&self, case: &Case, bound: Vec<Bound>) -> Result<Reply, Failure> {
        let client = self
            .pool()?
            .get()
            .await
            .map_err(|error| Failure::Pool(error.to_string()))?;
        if !self.prepared_statements || case.unnamed.load(Ordering::Relaxed) {
            return self.run_unnamed(&client, case, &bound).await;
        }
        match self.run_prepared(&client, case, &bound).await {
            // Prepare the statement again, once, and check it again.
            Err(Failure::Database(error)) if stale(&error) => {
                client.statement_cache.remove(&case.sql, &[]);
                match self.run_prepared(&client, case, &bound).await {
                    Err(Failure::Database(error)) if stale(&error) => {
                        client.statement_cache.remove(&case.sql, &[]);
                        case.unnamed.store(true, Ordering::Relaxed);
                        eprintln!(
                            "[quickset] WARNING: {}: the database keeps an out-of-date prepared \
                             statement; this statement is sent unnamed until a restart",
                            self.name
                        );
                        self.run_unnamed(&client, case, &bound).await
                    }
                    reply => reply,
                }
            }
            reply => reply,
        }
    }

    /// Run a statement that is prepared once on this connection and kept.
    async fn run_prepared(
        &self,
        client: &Client,
        case: &Case,
        bound: &[Bound],
    ) -> Result<Reply, Failure> {
        let statement = client.prepare_cached(&case.sql).await?;
        self.check_columns(
            statement
                .columns()
                .iter()
                .map(|column| column.type_().oid()),
        )?;
        let expected = statement.params();
        if expected.len() != bound.len() {
            return Err(Failure::Mismatch(
                "PostgreSQL now expects another number of parameters".to_owned(),
            ));
        }
        if expected
            .iter()
            .map(Type::oid)
            .eq(case.binds.iter().map(|bind| bind.oid))
        {
            let rows = client.query_raw(&statement, bound).await?;
            return self.write_rows(rows, false).await;
        }
        // A migration changed the type of a column that a parameter meets.
        let refitted = bound
            .iter()
            .zip(expected)
            .map(|(value, type_)| value.refit(type_.oid()))
            .collect::<Option<Vec<_>>>()
            .ok_or_else(|| {
                Failure::Mismatch(
                    "a parameter does not fit the type that PostgreSQL now expects".to_owned(),
                )
            })?;
        let rows = client.query_raw(&statement, &refitted).await?;
        self.write_rows(rows, false).await
    }

    /// Send the query as an unnamed statement, with the type of each parameter.
    /// Parse, bind and execute go in one message, so a pooler in transaction
    /// mode runs them on one server connection.
    async fn run_unnamed(
        &self,
        client: &Client,
        case: &Case,
        bound: &[Bound],
    ) -> Result<Reply, Failure> {
        let params = case
            .binds
            .iter()
            .zip(bound)
            .map(|(bind, value)| {
                Type::from_oid(bind.oid)
                    .map(|type_| (value, type_))
                    .ok_or_else(|| {
                        Failure::Mismatch(format!("unknown parameter type {}", bind.oid))
                    })
            })
            .collect::<Result<Vec<_>, _>>()?;
        let rows = client.query_typed_raw(&case.sql, params).await?;
        self.write_rows(rows, true).await
    }

    /// Write the rows as JSON. `check` checks the column types of the first
    /// row, where they were not checked before the query.
    async fn write_rows(&self, rows: RowStream, check: bool) -> Result<Reply, Failure> {
        pin_mut!(rows);
        let mut body = Vec::with_capacity(512);
        if !self.many {
            return match rows.try_next().await? {
                Some(row) => {
                    if check {
                        self.check_row(&row)?;
                    }
                    self.write_row(&mut body, &row)?;
                    Ok(Reply::ok(body))
                }
                None => Ok(Reply::not_found()),
            };
        }
        body.push(b'[');
        let mut first = true;
        while let Some(row) = rows.try_next().await? {
            if first {
                if check {
                    self.check_row(&row)?;
                }
            } else {
                body.push(b',');
            }
            first = false;
            self.write_row(&mut body, &row)?;
        }
        body.push(b']');
        Ok(Reply::ok(body))
    }

    fn check_row(&self, row: &Row) -> Result<(), Failure> {
        self.check_columns(row.columns().iter().map(|column| column.type_().oid()))
    }

    /// Refuse to read columns whose types changed since the route was declared.
    fn check_columns(&self, mut oids: impl ExactSizeIterator<Item = u32>) -> Result<(), Failure> {
        let matches = oids.len() == self.columns.len()
            && self
                .columns
                .iter()
                .all(|column| oids.next().is_some_and(|oid| column.kind.reads(oid)));
        if matches {
            Ok(())
        } else {
            Err(Failure::Mismatch(
                "PostgreSQL now returns other column types".to_owned(),
            ))
        }
    }

    fn write_row(&self, out: &mut Vec<u8>, row: &Row) -> Result<(), Failure> {
        out.push(b'{');
        for (position, column) in self.columns.iter().enumerate() {
            if position > 0 {
                out.push(b',');
            }
            out.extend_from_slice(&column.key);
            match row.try_get::<_, Option<Raw<'_>>>(position)? {
                Some(Raw(raw)) => write_value(out, column.kind, raw)?,
                None if column.nullable => out.extend_from_slice(b"null"),
                // Django-Bolt answers 500 here too: the row fails the response type.
                None => {
                    return Err(Failure::Mismatch(format!(
                        "column {position} is NULL and its field is not optional"
                    )));
                }
            }
        }
        out.push(b'}');
        Ok(())
    }
}

fn default_of(param: &ParamSpec) -> Result<Option<Value>, String> {
    if param.required {
        return Ok(None);
    }
    let default = param
        .default
        .as_ref()
        .ok_or_else(|| format!("the optional parameter {} has no default", param.name))?;
    let value = match param.kind {
        ParamKind::Int => default.as_i64().map(Value::Int),
        ParamKind::Str => default.as_str().map(|text| Value::Str(text.to_owned())),
        ParamKind::Bool => default.as_bool().map(Value::Bool),
    };
    value
        .map(Some)
        .ok_or_else(|| format!("the default of {} does not have its type", param.name))
}
