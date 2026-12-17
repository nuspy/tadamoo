use agent_desktop_core::{Deadline, DeliverySemantics};

use super::tests::run_at;
use super::{end_input_session, send_chunks};
use crate::input::keyboard::keysym_step::KeysymStep;

const TEST: &str = "input::wayland::edge_send::replay_tests::";

fn tap(keysym: u32) -> Vec<KeysymStep> {
    [true, false]
        .map(|down| KeysymStep { keysym, down })
        .to_vec()
}

#[test]
fn a_kept_session_whose_key_reached_the_compositor_is_never_replayed() {
    run_at(
        TEST,
        "a_kept_session_whose_key_reached_the_compositor_is_never_replayed",
        |script| script.lose_reply_on("key:62:down"),
        |_| {
            let live = Deadline::after(10_000).expect("a deadline");
            send_chunks(&[tap(0x61)], &mut || Ok(()), live).expect("the session is kept");
            let short = Deadline::after(1_500).expect("a deadline");
            let error = send_chunks(&[tap(0x62)], &mut || Ok(()), short)
                .expect_err("the key arrived and its reply was lost");
            assert_eq!(error.disposition, DeliverySemantics::uncertain());
            let details = error.details.as_ref().expect("delivery evidence");
            assert_eq!(details["physical_delivery_started"], true);
            assert!(
                error
                    .suggestion
                    .as_deref()
                    .is_some_and(|hint| hint.contains("before retrying"))
            );
            end_input_session();
        },
        |script| {
            let calls = script.calls();
            let count = |label: &str| calls.iter().filter(|call| *call == label).count();
            assert_eq!(count("CreateSession"), 1, "{calls:?}");
            assert_eq!(count("key:62:down"), 1, "{calls:?}");
        },
    );
}
