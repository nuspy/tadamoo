//! `ActionOps` for the Windows adapter: declared foreground effects, action
//! dispatch and scroll-into-view.

use agent_desktop_core::actions::action_request::ActionRequest;
use agent_desktop_core::{
    Action, ActionOps, ActionResult, AdapterError, Deadline, DeclaredEffect, Effect,
    InteractionLease, InteractionPolicy, NativeHandle,
};

use crate::adapter::WindowsAdapter;

impl ActionOps for WindowsAdapter {
    fn foreground_effect(
        &self,
        _handle: &NativeHandle,
        request: &ActionRequest,
        _deadline: Deadline,
    ) -> Result<Option<DeclaredEffect>, AdapterError> {
        Ok(match request.action {
            Action::SetFocus => Some(DeclaredEffect {
                effect: Effect::FocusSteal,
                kind: "focus",
            }),
            _ => None,
        })
    }

    fn execute_action(
        &self,
        handle: &NativeHandle,
        request: ActionRequest,
        lease: &InteractionLease,
    ) -> Result<ActionResult, AdapterError> {
        crate::actions::dispatch::execute_action_impl(handle, request, lease)
    }

    fn scroll_into_view(
        &self,
        handle: &NativeHandle,
        policy: InteractionPolicy,
        lease: &InteractionLease,
    ) -> Result<(), AdapterError> {
        crate::actions::scroll_into_view::scroll_into_view_outcome(handle, lease, policy)
            .map(|_| ())
    }
}
