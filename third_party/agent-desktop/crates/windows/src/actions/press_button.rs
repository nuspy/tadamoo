//! A press of a classic button by a posted message.
//!
//! The accessibility press runs the button's handler inside the call. A handler that opens a
//! modal dialog then keeps its thread inside that call until the dialog closes, and every read
//! of the program's windows, the dialog included, times out. A button that is a window of its
//! own (user32, WinForms, VCL) can be told by a message that is posted: the handler runs from
//! the program's own message loop, as after a real click, and the program stays readable. A
//! user32 button is reported to its parent with `WM_COMMAND`, because `BM_CLICK` can fail in a
//! dialog that is not active; the classes built on it take `BM_CLICK`. A button that is off, or
//! whose parent is off behind a dialog, is left to the caller's own route.

pub(crate) const POSTED_PRESS_LABEL: &str = "Win32.PostedClick";

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum PostedPress {
    ToParent,
    ToButton,
}

/// How a button of this window class is told it was pressed; `None` when the class is not a button.
pub(crate) fn posted_press(class: &str) -> Option<PostedPress> {
    if class.eq_ignore_ascii_case("button") {
        Some(PostedPress::ToParent)
    } else if class.to_ascii_lowercase().contains("button") {
        Some(PostedPress::ToButton)
    } else {
        None
    }
}

#[cfg(target_os = "windows")]
mod imp {
    use super::{PostedPress, posted_press};
    use crate::tree::element::UIAElement;
    use crate::tree::properties::property_ids::TreeProperty;
    use crate::tree::properties::read_one;
    use agent_desktop_core::{AdapterError, DeliveryOutcome};
    use std::ffi::c_void;
    use uiautomation::types::ControlType;
    use windows_sys::Win32::UI::Input::KeyboardAndMouse::IsWindowEnabled;
    use windows_sys::Win32::UI::WindowsAndMessaging::{
        BM_CLICK, BN_CLICKED, GA_ROOT, GetAncestor, GetClassNameW, GetDlgCtrlID, GetParent,
        PostMessageW, WM_COMMAND,
    };

    fn window_class(window: *mut c_void) -> String {
        let mut buffer = [0u16; 256];
        let length = unsafe { GetClassNameW(window, buffer.as_mut_ptr(), 256) };
        String::from_utf16_lossy(&buffer[..usize::try_from(length).unwrap_or(0)])
    }

    /// The button's own window and how it is pressed, when the element is a classic button that is on.
    pub(crate) fn classic_button(element: &UIAElement) -> Option<(isize, PostedPress)> {
        if read_one(element, TreeProperty::ControlType).number()
            != Some(ControlType::Button as i32)
        {
            return None;
        }
        let handle: isize = element.0.get_native_window_handle().ok()?.into();
        let window = handle as *mut c_void;
        if window.is_null() {
            return None;
        }
        let how = posted_press(&window_class(window))?;
        let on = unsafe {
            IsWindowEnabled(window) != 0 && IsWindowEnabled(GetAncestor(window, GA_ROOT)) != 0
        };
        on.then_some((handle, how))
    }

    pub(crate) fn press_posted(
        handle: isize,
        how: PostedPress,
    ) -> Result<DeliveryOutcome, AdapterError> {
        let window = handle as *mut c_void;
        let posted = unsafe {
            match how {
                PostedPress::ToButton => PostMessageW(window, BM_CLICK, 0, 0),
                PostedPress::ToParent => {
                    let id = (GetDlgCtrlID(window) as usize) & 0xffff;
                    let clicked = ((BN_CLICKED as usize) << 16) | id;
                    PostMessageW(GetParent(window), WM_COMMAND, clicked, handle)
                }
            }
        };
        Ok(if posted == 0 {
            DeliveryOutcome::NotDelivered
        } else {
            DeliveryOutcome::from_delivery(true, false)
        })
    }
}

#[cfg(target_os = "windows")]
pub(crate) use imp::{classic_button, press_posted};

#[cfg(test)]
#[path = "press_button_tests.rs"]
mod tests;
