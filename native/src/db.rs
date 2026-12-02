//! The Tokio runtime and the connection pools of the executor.
//!
//! Both start on the first request, never at import. `runbolt --processes N`
//! forks its workers after the import, and a thread or a socket that exists
//! before the fork is not usable in a worker.

use std::collections::HashMap;
use std::sync::{Mutex, OnceLock};
use std::time::Duration;

use deadpool_postgres::{
    Config, ManagerConfig, Pool, PoolConfig, RecyclingMethod, Runtime as PoolRuntime, Timeouts,
};
use tokio::runtime::Runtime;
use tokio_postgres::NoTls;

use crate::spec::DatabaseSpec;

/// How long a request waits for a connection before it gets a 500.
const CONNECTION_TIMEOUT: Duration = Duration::from_secs(10);

static RUNTIME: OnceLock<Runtime> = OnceLock::new();
static POOLS: Mutex<Option<HashMap<DatabaseSpec, Pool>>> = Mutex::new(None);

/// The runtime that runs every query. The first route that serves a request
/// sets the number of threads.
pub fn runtime(worker_threads: usize) -> &'static Runtime {
    RUNTIME.get_or_init(|| {
        tokio::runtime::Builder::new_multi_thread()
            .worker_threads(worker_threads.max(1))
            .thread_name("quickset")
            .enable_all()
            .build()
            .expect("cannot start the Tokio runtime of quickset")
    })
}

/// The pool of one database. Routes that read the same database share it.
pub fn pool(database: &DatabaseSpec, size: usize) -> Result<Pool, String> {
    let mut pools = POOLS
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner());
    let pools = pools.get_or_insert_with(HashMap::new);
    if let Some(pool) = pools.get(database) {
        return Ok(pool.clone());
    }
    let pool = create_pool(database, size)?;
    pools.insert(database.clone(), pool.clone());
    Ok(pool)
}

fn create_pool(database: &DatabaseSpec, size: usize) -> Result<Pool, String> {
    let mut config = Config::new();
    config.host = Some(database.host.clone());
    config.port = Some(database.port);
    config.user = Some(database.user.clone());
    config.password = database.password.clone();
    config.dbname = Some(database.dbname.clone());
    // The session settings that Django gives its own connections.
    config.options = Some(database.options.clone());
    config.application_name = Some(database.application_name.clone());
    config.manager = Some(ManagerConfig {
        recycling_method: RecyclingMethod::Fast,
    });
    let mut pool_config = PoolConfig::new(size.max(1));
    pool_config.timeouts = Timeouts {
        wait: Some(CONNECTION_TIMEOUT),
        create: Some(CONNECTION_TIMEOUT),
        recycle: Some(CONNECTION_TIMEOUT),
    };
    config.pool = Some(pool_config);
    config
        .create_pool(Some(PoolRuntime::Tokio1), NoTls)
        .map_err(|error| format!("cannot make the connection pool: {error}"))
}

/// Close every pool. The next request opens new connections.
pub fn shutdown() {
    let mut pools = POOLS
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner());
    if let Some(pools) = pools.take() {
        for pool in pools.values() {
            pool.close();
        }
    }
}
