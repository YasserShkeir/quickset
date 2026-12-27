//! The native executor of quickset.
//!
//! `quickset.native` (Python) checks a route and writes its specification.
//! `make_handler` turns that specification into a handler for a Django-Bolt
//! native route. Django-Bolt then calls the handler for each request, and no
//! Python runs: the handler reads the parameters, sends the statement to
//! PostgreSQL and writes the JSON.

mod db;
mod json;
mod params;
mod route;
mod spec;

use std::ffi::{CString, c_void};
use std::sync::mpsc;
use std::time::Duration;

use bolt_native_abi::{self as abi, CAPSULE_NAME, HandlerV1};
use pyo3::exceptions::{PyRuntimeError, PyTimeoutError, PyTypeError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::PyBytes;

use crate::route::Route;

/// The entry point that Django-Bolt calls for each request of a quickset route.
unsafe extern "C" fn call_route(
    ctx: *mut c_void,
    request: *const abi::Request,
    complete: abi::CompleteFn,
    token: *mut c_void,
) {
    // SAFETY: `make_handler` puts a leaked `Route` in `ctx`, so it lives for
    // the whole process. Django-Bolt passes the arguments of one call.
    let route: &'static Route = unsafe { &*ctx.cast::<Route>() };
    unsafe {
        abi::serve(request, complete, token, |request, responder| {
            route.handle(request, responder)
        })
    };
}

/// Build the handler of one route from its JSON specification.
///
/// Returns the capsule to give `BoltAPI.native_route`. The route lives until
/// the process ends, as the contract of a native route requires.
#[pyfunction]
fn make_handler(py: Python<'_>, spec: &str) -> PyResult<Py<PyAny>> {
    let spec = serde_json::from_str(spec)
        .map_err(|error| PyValueError::new_err(format!("bad route specification: {error}")))?;
    let route = Route::new(spec).map_err(PyValueError::new_err)?;
    let name = CString::new(route.name())
        .map_err(|_| PyValueError::new_err("the route name has a NUL byte"))?;

    let route: &'static Route = Box::leak(Box::new(route));
    let handler: &'static HandlerV1 = Box::leak(Box::new(HandlerV1::new(
        Box::leak(name.into_boxed_c_str()),
        std::ptr::from_ref(route).cast_mut().cast(),
        call_route,
    )));
    // SAFETY: the handler is leaked, and the capsule name is a static C string.
    unsafe {
        let capsule = pyo3::ffi::PyCapsule_New(
            std::ptr::from_ref(handler).cast_mut().cast(),
            CAPSULE_NAME.as_ptr(),
            None,
        );
        Ok(Bound::from_owned_ptr_or_err(py, capsule)?.unbind())
    }
}

/// What `call` gives Python: the status, the headers and the body.
type CallResult = (u16, Vec<(String, String)>, Py<PyBytes>);

struct Completed {
    status: u16,
    headers: Vec<(String, String)>,
    body: Vec<u8>,
}

/// The completion function of `call`: copy the response and wake the caller.
unsafe extern "C" fn complete_call(token: *mut c_void, response: *const abi::Response) {
    // SAFETY: `call` made the token from a boxed sender, and a handler gives it back once.
    let sender = unsafe { Box::from_raw(token.cast::<mpsc::Sender<Option<Completed>>>()) };
    // SAFETY: a response that is not null is valid during this call.
    let completed = unsafe { response.as_ref() }.map(|response| {
        let headers = if response.n_headers == 0 || response.headers.is_null() {
            &[]
        } else {
            unsafe { std::slice::from_raw_parts(response.headers, response.n_headers) }
        };
        Completed {
            status: response.status,
            headers: headers
                .iter()
                .map(|pair| unsafe {
                    (
                        String::from_utf8_lossy(pair.name.as_bytes()).into_owned(),
                        String::from_utf8_lossy(pair.value.as_bytes()).into_owned(),
                    )
                })
                .collect(),
            body: unsafe { response.body.as_bytes() }.to_vec(),
        }
    });
    // The receiver is gone after a timeout. There is nothing to do then.
    let _ = sender.send(completed);
}

/// Call a handler as Django-Bolt calls it, without a server.
///
/// For tests and for `manage.py quickset verify`: it gives the response of a
/// native route in an environment where Django-Bolt has no native routes.
/// Returns `(status, headers, body)`.
#[pyfunction]
#[pyo3(signature = (capsule, path, query = "", path_params = Vec::new(), method = "GET", timeout = 30.0))]
fn call(
    py: Python<'_>,
    capsule: &Bound<'_, PyAny>,
    path: &str,
    query: &str,
    path_params: Vec<(String, String)>,
    method: &str,
    timeout: f64,
) -> PyResult<CallResult> {
    // SAFETY: the capsule is alive while it is bound.
    let handler = unsafe {
        if pyo3::ffi::PyCapsule_IsValid(capsule.as_ptr(), CAPSULE_NAME.as_ptr()) != 1 {
            return Err(PyTypeError::new_err(
                "expected a django_bolt.native_handler.v1 capsule",
            ));
        }
        &*pyo3::ffi::PyCapsule_GetPointer(capsule.as_ptr(), CAPSULE_NAME.as_ptr())
            .cast::<HandlerV1>()
    };
    let entry = handler
        .call
        .ok_or_else(|| PyValueError::new_err("the handler has no call function"))?;
    let context = handler.ctx as usize;

    let received = py.detach(move || {
        let (sender, receiver) = mpsc::channel::<Option<Completed>>();
        let pairs: Vec<abi::Pair> = path_params
            .iter()
            .map(|(name, value)| abi::Pair {
                name: abi::Slice::from_bytes(name.as_bytes()),
                value: abi::Slice::from_bytes(value.as_bytes()),
            })
            .collect();
        let request = abi::Request {
            size: std::mem::size_of::<abi::Request>(),
            method: abi::Slice::from_bytes(method.as_bytes()),
            path: abi::Slice::from_bytes(path.as_bytes()),
            query: abi::Slice::from_bytes(query.as_bytes()),
            headers: std::ptr::null(),
            n_headers: 0,
            path_params: pairs.as_ptr(),
            n_path_params: pairs.len(),
            client_addr: abi::Slice::EMPTY,
            scheme: abi::Slice::from_bytes(b"http"),
            body: abi::Slice::EMPTY,
        };
        let token = Box::into_raw(Box::new(sender)).cast::<c_void>();
        // SAFETY: the request and what it borrows live until the handler
        // returns. The handler owns the token and gives it back once.
        unsafe { entry(context as *mut c_void, &request, complete_call, token) };
        receiver.recv_timeout(Duration::from_secs_f64(timeout))
    });

    match received {
        Ok(Some(completed)) => Ok((
            completed.status,
            completed.headers,
            PyBytes::new(py, &completed.body).unbind(),
        )),
        Ok(None) => Err(PyRuntimeError::new_err(
            "the handler completed without a response",
        )),
        Err(_) => Err(PyTimeoutError::new_err(
            "the handler did not complete in time",
        )),
    }
}

/// Close every database connection of the executor. The next request opens new ones.
#[pyfunction]
fn shutdown() {
    db::shutdown();
}

/// Write `text` as a JSON string, as the executor writes a text column.
#[pyfunction]
fn encode_string<'py>(py: Python<'py>, text: &str) -> Bound<'py, PyBytes> {
    let mut out = Vec::with_capacity(text.len() + 2);
    json::write_string(&mut out, text.as_bytes());
    PyBytes::new(py, &out)
}

/// Write a `timestamptz` (microseconds since 2000-01-01 UTC) as the executor
/// writes it, or `None` when Python has no such datetime.
#[pyfunction]
fn encode_timestamptz(py: Python<'_>, micros: i64) -> Option<Bound<'_, PyBytes>> {
    let mut out = Vec::with_capacity(34);
    json::write_timestamptz(&mut out, micros)
        .ok()
        .map(|()| PyBytes::new(py, &out))
}

/// Write a `date` (days since 2000-01-01) as the executor writes it, or `None`
/// when Python has no such date.
#[pyfunction]
fn encode_date(py: Python<'_>, days: i32) -> Option<Bound<'_, PyBytes>> {
    let mut out = Vec::with_capacity(12);
    json::write_date(&mut out, days)
        .ok()
        .map(|()| PyBytes::new(py, &out))
}

#[pymodule]
fn quickset_native(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add("__version__", env!("CARGO_PKG_VERSION"))?;
    module.add("SPEC_VERSION", spec::SPEC_VERSION)?;
    module.add_function(wrap_pyfunction!(make_handler, module)?)?;
    module.add_function(wrap_pyfunction!(call, module)?)?;
    module.add_function(wrap_pyfunction!(shutdown, module)?)?;
    module.add_function(wrap_pyfunction!(encode_string, module)?)?;
    module.add_function(wrap_pyfunction!(encode_timestamptz, module)?)?;
    module.add_function(wrap_pyfunction!(encode_date, module)?)?;
    Ok(())
}
