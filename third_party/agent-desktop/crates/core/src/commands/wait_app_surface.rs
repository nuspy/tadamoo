//! Menu and surface waits scoped to one application instance.

use crate::{
    AppError,
    adapter::PlatformAdapter,
    commands::{helpers::resolve_app_scope, wait_surface, wait_timeout},
};
use serde_json::{Value, json};
use std::time::{Duration, Instant};

pub(crate) struct AppScope {
    pub(crate) app: Option<String>,
    pub(crate) window_id: Option<String>,
}

impl AppScope {
    fn resolve(
        &self,
        adapter: &dyn PlatformAdapter,
        deadline: crate::Deadline,
    ) -> Result<crate::AppInfo, AppError> {
        resolve_app_scope(
            self.app.as_deref(),
            self.window_id.as_deref(),
            adapter,
            deadline,
        )
    }
}

pub(crate) fn wait_for_menu(
    scope: AppScope,
    open: bool,
    timeout_ms: u64,
    adapter: &dyn PlatformAdapter,
) -> Result<Value, AppError> {
    let start = Instant::now();
    let deadline = crate::Deadline::at(start, timeout_ms)?;
    let target = scope
        .resolve(adapter, deadline)
        .map_err(|error| match error {
            AppError::Adapter(error) => wait_timeout::menu(error, timeout_ms),
            other => other,
        })?;
    let process = crate::commands::helpers::process_identity(&target)?;
    adapter
        .wait_for_menu(process.clone(), open, deadline)
        .map_err(|error| {
            wait_timeout::menu(
                crate::ref_action::ref_action_wait_support::with_exited_process_state(
                    adapter, process, error, deadline,
                ),
                timeout_ms,
            )
        })?;
    let elapsed = start.elapsed().as_millis();
    Ok(json!({ "found": true, "elapsed_ms": elapsed }))
}

/// Polls the application's surface list until one of the asked kind is open.
/// A kind the platform cannot show is refused before the wait starts.
pub(crate) fn wait_for_surface(
    scope: AppScope,
    kind: Option<crate::SnapshotSurface>,
    timeout_ms: u64,
    adapter: &dyn PlatformAdapter,
) -> Result<Value, AppError> {
    if let Some(kind) = kind {
        adapter.check_surface_support(kind)?;
    }
    let start = Instant::now();
    let deadline = crate::Deadline::at(start, timeout_ms)?;
    let target = scope.resolve(adapter, deadline)?;
    let process = crate::commands::helpers::process_identity(&target)?;
    let open = |surfaces: &[crate::SurfaceInfo]| {
        surfaces
            .iter()
            .find(|surface| wait_surface::is_kind(surface, kind))
            .cloned()
    };
    let mut last_observed = None;
    let mut last_error = None;
    loop {
        match adapter.list_surfaces(process.clone(), deadline) {
            Ok(surfaces) => {
                if let Some(surface) = open(&surfaces) {
                    return Ok(json!({
                        "found": true,
                        "surface": surface,
                        "elapsed_ms": start.elapsed().as_millis(),
                    }));
                }
                last_observed = Some(surfaces);
            }
            Err(error) if wait_timeout::is_deadline_expired(&error) => break,
            Err(error) if error.is_retryable_poll_failure() => {
                last_error = Some(json!({ "code": error.code.as_str(), "message": error.message }));
            }
            Err(error) => return Err(error.into()),
        }
        if deadline.is_expired() {
            break;
        }
        deadline.pause(Duration::from_millis(100));
    }
    wait_timeout::surface(kind, timeout_ms, last_observed.as_deref(), last_error)
}
