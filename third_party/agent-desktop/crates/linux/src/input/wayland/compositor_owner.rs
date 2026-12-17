//! Proof that the owner of the compositor input service is the compositor of
//! this session. Any process of the user can claim a name on the session bus,
//! and the owner of the input service receives every key typed through it, so
//! the owner is trusted only when it holds the listener of the session's
//! Wayland socket.

use agent_desktop_core::{AdapterError, Deadline};
use serde_json::json;

use super::desktop_error::semantic_action_refusal;
use crate::system::display::session_capabilities::{DesktopTransport, SessionCapabilities};
use crate::system::process::protected::is_display_owner;

/// Refuses unless `owner`, the process that owns `service`, holds the
/// listener of the session's Wayland socket. A process whose ownership cannot
/// be read is refused too. A session with no Wayland socket has no compositor
/// to compare with and is let through unchanged.
pub(super) fn require_compositor(
    service: &str,
    owner: u32,
    deadline: Deadline,
) -> Result<(), AdapterError> {
    let caps = SessionCapabilities::current();
    if !matches!(caps.desktop(), DesktopTransport::Wayland(_)) {
        return Ok(());
    }
    if is_display_owner(&caps, owner, deadline)? {
        return Ok(());
    }
    Err(semantic_action_refusal(format!(
        "The owner of {service} is not the compositor that serves this Wayland session, so no key was sent to it"
    ))
    .with_details(json!({
        "cause": "input_service_not_compositor",
        "backend": service,
        "owner_pid": owner,
        "physical_delivery_started": false,
    })))
}

#[cfg(test)]
#[path = "compositor_owner_tests.rs"]
mod tests;
