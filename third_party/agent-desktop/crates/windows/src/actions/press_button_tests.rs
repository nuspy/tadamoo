use super::*;

#[test]
fn a_user32_button_is_reported_to_its_parent_and_the_classes_built_on_it_take_the_click() {
    assert_eq!(posted_press("Button"), Some(PostedPress::ToParent));
    assert_eq!(
        posted_press("WindowsForms10.BUTTON.app.0.141b42a_r8_ad1"),
        Some(PostedPress::ToButton)
    );
    assert_eq!(posted_press("TButton"), Some(PostedPress::ToButton));
}

#[test]
fn what_is_not_a_button_window_is_left_to_the_accessibility_routes() {
    assert_eq!(posted_press("Edit"), None);
    assert_eq!(posted_press("Chrome_RenderWidgetHostHWND"), None);
    assert_eq!(posted_press(""), None);
}
