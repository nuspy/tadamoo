use std::time::Duration;

use super::{ACTIVE_BUDGET, Poll, active_of, active_verdict, poll_after, poll_reads};
use crate::tree::test_support::helpers::words;

fn check_of(error: &agent_desktop_core::AdapterError) -> Option<&str> {
    error.details.as_ref()?["check"].as_str()
}

fn polls_until_settled(reads: &[Option<bool>], budget: Duration) -> (Poll, usize) {
    let limit = poll_reads(budget);
    for (attempt, read) in reads.iter().enumerate() {
        match poll_after(*read, attempt as u128, limit) {
            Poll::PauseThenRead => {}
            done => return (done, attempt),
        }
    }
    (Poll::PauseThenRead, reads.len())
}

#[test]
fn a_state_set_with_the_active_bit_is_active() {
    assert!(active_of(&words(&[1, 25])));
}

#[test]
fn a_state_set_without_the_active_bit_is_inactive() {
    assert!(!active_of(&words(&[8, 25])));
}

#[test]
fn the_active_bit_is_read_from_its_own_position_only() {
    assert!(!active_of(&words(&[33])));
}

#[test]
fn the_first_check_of_an_inactive_frame_refuses_before_any_key() {
    let error = active_verdict(true, Some(false)).unwrap_err();
    assert_eq!(check_of(&error), Some("window_active"));
    assert_eq!(
        error.disposition,
        agent_desktop_core::DeliverySemantics::not_delivered()
    );
    assert!(error.suggestion.as_deref().unwrap().contains("dialog"));
}

#[test]
fn a_later_check_that_finds_the_frame_inactive_does_not_claim_nothing_was_sent() {
    let error = active_verdict(false, Some(false)).unwrap_err();
    assert_eq!(check_of(&error), Some("window_active"));
    assert_ne!(
        error.disposition,
        agent_desktop_core::DeliverySemantics::not_delivered()
    );
    assert_eq!(poll_reads(Duration::ZERO), 0);
    assert_eq!(
        poll_after(Some(false), 0, poll_reads(Duration::ZERO)),
        Poll::Spent,
        "a later check reads once and never pauses"
    );
}

#[test]
fn an_unreadable_frame_refuses_with_its_cause_before_any_key() {
    let error = active_verdict(true, None).unwrap_err();
    assert_eq!(check_of(&error), Some("window_active"));
    assert_eq!(
        error.disposition,
        agent_desktop_core::DeliverySemantics::not_delivered()
    );
    assert_eq!(error.details.expect("details")["cause"], "unreadable");
}

#[test]
fn a_frame_that_never_reports_active_spends_the_whole_budget_then_refuses() {
    let reads = vec![Some(false); 100];
    let (verdict, attempt) = polls_until_settled(&reads, ACTIVE_BUDGET);
    assert_eq!(verdict, Poll::Spent);
    assert_eq!(attempt as u128, poll_reads(ACTIVE_BUDGET));
    assert!(active_verdict(true, Some(false)).is_err());
}

#[test]
fn a_frame_that_becomes_active_after_two_polls_proceeds() {
    let (verdict, attempt) =
        polls_until_settled(&[Some(false), Some(false), Some(true)], ACTIVE_BUDGET);
    assert_eq!((verdict, attempt), (Poll::Settled, 2));
    assert!(active_verdict(true, Some(true)).is_ok());
}

#[test]
fn a_frame_that_loses_active_between_chunks_stops_the_delivery_there() {
    assert!(active_verdict(true, Some(true)).is_ok());
    assert!(active_verdict(false, Some(true)).is_ok());
    assert!(active_verdict(false, Some(true)).is_ok());
    let error = active_verdict(false, Some(false)).unwrap_err();
    assert_eq!(check_of(&error), Some("window_active"));
    assert_eq!(error.details.expect("details")["cause"], "lost");
}
