//! The specification of one route, as `quickset.native` writes it in JSON.
//!
//! Python checked everything before it wrote this: each statement was
//! described by PostgreSQL, and each type here is one the executor reads.

use serde::Deserialize;

/// The format of the specification. `quickset.native` has the same number, and
/// refuses an executor that has another one. Change both together, whenever a
/// quickset and an executor from before the change would misread each other.
pub const SPEC_VERSION: u32 = 1;

#[derive(Deserialize)]
pub struct RouteSpec {
    /// For log lines, for example `GET /articles`.
    pub name: String,
    /// True for a list of rows. False for the first row, or 404.
    pub many: bool,
    pub database: DatabaseSpec,
    pub pool_size: usize,
    pub worker_threads: usize,
    /// True: each statement is prepared once on each connection, and kept.
    /// False: each query is sent as an unnamed statement, for a pooler in
    /// transaction mode that does not keep named statements.
    #[serde(default = "yes")]
    pub prepared_statements: bool,
    /// `DJANGO_BOLT_MAX_PARAM_LENGTH` of Django-Bolt.
    pub max_param_length: usize,
    /// The most digits of an `int`, as Django-Bolt limits them.
    pub max_int_digits: usize,
    pub params: Vec<ParamSpec>,
    pub axes: Vec<AxisSpec>,
    /// In row-major order over `axes`. `None` is an empty result with no query.
    pub cases: Vec<Option<CaseSpec>>,
    pub columns: Vec<ColumnSpec>,
}

fn yes() -> bool {
    true
}

#[derive(Deserialize, Clone, PartialEq, Eq, Hash)]
pub struct DatabaseSpec {
    pub host: String,
    pub port: u16,
    pub user: String,
    pub password: Option<String>,
    pub dbname: String,
    pub options: String,
    pub application_name: String,
}

#[derive(Deserialize, Clone, Copy, PartialEq, Eq, Debug)]
#[serde(rename_all = "lowercase")]
pub enum ParamKind {
    Int,
    Str,
    Bool,
}

#[derive(Deserialize, Clone, Copy, PartialEq, Eq)]
#[serde(rename_all = "lowercase")]
pub enum ParamSource {
    Path,
    Query,
}

#[derive(Deserialize)]
pub struct ParamSpec {
    pub name: String,
    pub kind: ParamKind,
    pub source: ParamSource,
    pub required: bool,
    pub default: Option<serde_json::Value>,
}

#[derive(Deserialize)]
pub struct AxisSpec {
    /// The position of the parameter in `params`.
    pub param: usize,
    pub kind: ParamKind,
    /// The lower bound of each range after the first, as text: 2^63 does not fit an i64.
    pub cuts: Vec<String>,
}

#[derive(Deserialize)]
pub struct CaseSpec {
    pub sql: String,
    pub binds: Vec<BindSpec>,
}

#[derive(Deserialize)]
pub struct BindSpec {
    /// The position of the parameter in `params`.
    pub param: usize,
    /// The type that PostgreSQL expects for this `$n`.
    pub oid: u32,
}

#[derive(Deserialize, Clone, Copy, PartialEq, Eq, Debug)]
#[serde(rename_all = "lowercase")]
pub enum ColumnKind {
    Int2,
    Int4,
    Int8,
    Text,
    Bool,
    Date,
    Timestamptz,
    Uuid,
}

#[derive(Deserialize)]
pub struct ColumnSpec {
    /// The JSON key, already quoted and escaped, for example `"authorId"`.
    pub key: String,
    pub kind: ColumnKind,
    pub nullable: bool,
}
