use crate::{
    AppError, Modifier, MouseButton, MouseEvent, MouseEventKind, Point,
    adapter::PlatformAdapter,
    commands::{
        operation_response::operation_response,
        point_resolve::{require_cursor_policy, require_pointer_capability},
    },
    context::CommandContext,
};
use serde_json::{Value, json};

pub struct MouseClickArgs {
    pub x: f64,
    pub y: f64,
    pub button: MouseButton,
    pub count: u32,
    pub modifiers: Vec<Modifier>,
    pub window_id: Option<String>,
}

pub fn execute(
    args: MouseClickArgs,
    adapter: &dyn PlatformAdapter,
    context: &CommandContext,
) -> Result<Value, AppError> {
    if args.window_id.is_none() {
        require_cursor_policy(context, "mouse-click")?;
        require_pointer_capability(adapter)?;
    }
    crate::validate_mouse_click_count(args.count)?;
    let point = Point {
        x: args.x,
        y: args.y,
    };
    point.validate()?;
    let event = MouseEvent {
        kind: MouseEventKind::Click { count: args.count },
        point,
        button: args.button,
        modifiers: args.modifiers,
    };
    if let Some(window_id) = &args.window_id {
        let lease = crate::commands::helpers::acquire_interaction_lease(adapter)?;
        let report = adapter.mouse_click_for_window(
            window_id,
            event,
            context.physical_input_policy(),
            &lease,
        )?;
        return operation_response(
            &report,
            json!({ "window_id": window_id, "window_x": args.x, "window_y": args.y, "count": args.count }),
        );
    }
    let deadline = crate::Deadline::standard()?;
    crate::commands::point_resolve::require_point_on_display(adapter, &event.point, deadline)?;
    let _cursor = crate::cursor_overlay::hold_cursor(context, deadline);
    let lease = crate::commands::helpers::acquire_interaction_lease(adapter)?;
    let result = crate::cursor_overlay::dispatch_mouse_event_with_cursor(
        adapter, context, event, true, &lease,
    );
    operation_response(
        &result?,
        json!({ "x": args.x, "y": args.y, "count": args.count }),
    )
}

#[cfg(test)]
#[path = "mouse_click_tests.rs"]
mod tests;
