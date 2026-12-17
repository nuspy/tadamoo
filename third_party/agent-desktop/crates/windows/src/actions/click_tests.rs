use super::readback_proves_effect;

#[test]
fn a_list_readback_proves_the_effect_only_when_no_native_combo_owns_the_item() {
    for owned in [false, true] {
        for selected in [false, true] {
            assert_eq!(
                readback_proves_effect(owned, selected),
                selected && !owned,
                "owned={owned} selected={selected}"
            );
        }
    }
}
