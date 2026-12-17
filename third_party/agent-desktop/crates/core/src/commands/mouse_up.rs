use crate::{AppError, Modifier, MouseButton, adapter::PlatformAdapter, context::CommandContext};
use serde_json::Value;

pub struct MouseUpArgs {
    pub x: f64,
    pub y: f64,
    pub button: MouseButton,
    pub modifiers: Vec<Modifier>,
}

pub fn execute(
    _args: MouseUpArgs,
    _adapter: &dyn PlatformAdapter,
    _context: &CommandContext,
) -> Result<Value, AppError> {
    Err(crate::commands::input_hold_policy::reject(
        "mouse-up",
        "mouse-click or drag",
    ))
}

#[cfg(test)]
#[path = "mouse_up_tests.rs"]
mod tests;
