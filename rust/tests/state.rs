use maple_exp::{
    cadence::Forecast,
    command::Command,
    ledger::{Ledger, Mode},
    quiz::Quiz,
};

#[test]
fn timeout_and_ui_have_one_owner() {
    for choice in 0..3 {
        let command = Command::default();
        assert!(match choice {
            0 => command.start(),
            1 => command.cancel(),
            _ => command.expire(),
        });
        assert!(!command.cancel() && !command.start() && !command.expire());
        assert_eq!(command.finish(), choice == 0);
        assert!(!command.finish());
    }
}

#[test]
fn old_worker_results_are_discarded() {
    let mut quiz = Quiz::<String>::default();
    let ticket = quiz.generation();
    assert!(quiz.accept(ticket, "first".into()));
    let next = quiz.clear().unwrap();
    assert!(!quiz.accept(ticket, "stale".into()));
    assert!(quiz.result.is_none());
    assert!(quiz.accept(next, "current".into()));
}

#[test]
fn freeze_reanchors_without_erasing_windows() {
    let mut t = Ledger::default();
    t.sample(1.0, 5, None, false);
    t.sample(2.0, 8, None, false);
    t.freeze();
    assert_eq!(t.sample(500.0, 150, None, false), ("baseline", 0));
    assert_eq!(t.total, 3);
    assert_eq!(t.rates.windows()[0].per_minute, Some(180.0));
}

#[test]
fn paused_drop_needs_explicit_resolution() {
    let mut t = Ledger::default();
    t.sample(1.0, 90, Some(100), false);
    t.sample(2.0, 3, None, false);
    t.pause();
    t.start();
    assert_eq!(t.mode, Mode::BlockedPaused);
    assert_eq!(t.confirm(3.0, 4, Some(120)), Some(14));
    assert_eq!(t.mode, Mode::Paused);
    t.start();
    assert_eq!(t.sample(9.0, 17, None, false), ("baseline", 0));
}

#[test]
fn account_overflow_keeps_reference_frame() {
    let mut t = Ledger::default();
    t.sample(0.0, 1, None, false);
    t.total = u64::MAX;
    assert_eq!(t.sample(1.0, 2, None, false), ("overflow", 0));
    assert_eq!(t.sample(1.0, 1, None, false), ("ok", 0));
}

#[test]
fn confirmed_absence_keeps_consumed_tiers() {
    let mut f = Forecast::default();
    f.end(1.0, true);
    assert_eq!(f.due(101.0, true), Some(20));
    f.end(105.0, false);
    assert_eq!(f.remaining(106.0), Some(15.0));
    assert_eq!(f.due(110.0, true), None);
    assert_eq!(f.due(117.0, true), Some(5));
    assert_eq!(f.due(120.0, true), None);
    f.clear();
    assert_eq!(f.remaining(122.0), None);
}
