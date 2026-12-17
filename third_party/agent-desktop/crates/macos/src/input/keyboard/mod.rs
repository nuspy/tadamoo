pub(crate) mod held_keys;
pub(crate) mod key_plan;
#[cfg(target_os = "macos")]
pub(super) mod keyboard_event;
pub(crate) mod keyboard_layout;
pub(crate) mod keyboard_map;

use agent_desktop_core::{AdapterError, Deadline, ErrorCode, KeyCombo};

#[cfg(target_os = "macos")]
pub(crate) fn synthesize_key(
    combo: &KeyCombo,
    target_pid: Option<i32>,
    deadline: Deadline,
) -> Result<(), AdapterError> {
    tracing::debug!(target_pid, "keyboard: synthesize atomic key press");
    let steps = key_plan::plan_steps(combo)?;
    keyboard_event::post_key(&steps, target_pid, deadline)
}

#[cfg(target_os = "macos")]
pub(crate) fn reject_standalone_key_state(
    _combo: &KeyCombo,
    _down: bool,
) -> Result<(), AdapterError> {
    Err(AdapterError::new(
        ErrorCode::ActionNotSupported,
        "Standalone key-down/key-up is unavailable in stateless mode",
    )
    .with_details(serde_json::json!({
        "raw_input_emitted": false,
        "requires_daemon_owned_transaction": true,
    }))
    .with_suggestion(
        "Use the atomic 'press' command; spanning key holds require a daemon-owned session that can release keys after disconnect",
    )
    .unsent())
}

#[cfg(target_os = "macos")]
pub(crate) fn synthesize_text(
    text: &str,
    target_pid: i32,
    deadline: Deadline,
    verify_target: impl FnMut(Deadline) -> Result<(), AdapterError>,
) -> Result<(), AdapterError> {
    tracing::debug!(
        characters = text.chars().count(),
        target_pid,
        "keyboard: synthesize Unicode text"
    );
    crate::input::keyboard::keyboard_event::post_text(text, target_pid, deadline, verify_target)
}

#[cfg(target_os = "macos")]
pub(crate) fn preflight_text(text: &str, deadline: Deadline) -> Result<(), AdapterError> {
    crate::input::keyboard::keyboard_event::preflight_text(text, deadline)
}

#[cfg(target_os = "macos")]
pub(crate) fn text_chunks(text: &str) -> Result<Vec<Vec<u16>>, AdapterError> {
    crate::input::keyboard::keyboard_event::text_chunks(text)
}

#[cfg(target_os = "macos")]
pub(crate) fn post_unicode_chunk(
    chunk: &[u16],
    target_pid: i32,
    deadline: Deadline,
    delivery: &mut crate::actions::DeliveryTracker,
) -> Result<(), AdapterError> {
    crate::input::keyboard::keyboard_event::post_unicode_chunk(
        chunk, target_pid, deadline, delivery,
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn standalone_key_state_is_rejected_without_emission() {
        let error = reject_standalone_key_state(
            &KeyCombo {
                key: "shift".into(),
                modifiers: Vec::new(),
            },
            true,
        )
        .expect_err("stateless holds must fail closed");

        assert_eq!(error.code, ErrorCode::ActionNotSupported);
        assert_eq!(error.details.unwrap()["raw_input_emitted"], false);
        assert_eq!(
            error.disposition,
            agent_desktop_core::DeliverySemantics::not_delivered()
        );
    }
}
