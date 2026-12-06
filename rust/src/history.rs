use std::path::Path;

use rusqlite::{Connection, OpenFlags, OptionalExtension};
use serde::Serialize;

#[derive(Serialize)]
pub struct Day {
    pub day: String,
    pub gain: i64,
    pub samples: i64,
}

/// Query legacy and current databases using columns in both schema versions.
pub fn days(path: &Path) -> rusqlite::Result<Vec<Day>> {
    let db = Connection::open_with_flags(path, OpenFlags::SQLITE_OPEN_READ_ONLY)?;
    db.pragma_update(None, "query_only", true)?;
    let mut query = db.prepare(
        "SELECT strftime('%Y-%m-%d', timestamp, 'unixepoch', '+8 hours') AS beijing_day,
                SUM(gain), COUNT(*) FROM samples GROUP BY beijing_day ORDER BY beijing_day",
    )?;
    query
        .query_map([], |row| {
            Ok(Day {
                day: row.get(0)?,
                gain: row.get(1)?,
                samples: row.get(2)?,
            })
        })?
        .collect()
}

/// Inspect a consistent read transaction, including the ledger anchor and
/// checkpoint. A concurrently appended row must not produce a mixed view.
pub fn resume(path: &Path) -> Result<crate::resume::Checkpoint, Box<dyn std::error::Error>> {
    let mut db = Connection::open_with_flags(path, OpenFlags::SQLITE_OPEN_READ_ONLY)?;
    let tx = db.transaction()?;
    let checkpoint = read_checkpoint(&tx)?;
    tx.commit()?;
    Ok(checkpoint)
}

pub(crate) fn read_checkpoint(
    tx: &rusqlite::Transaction<'_>,
) -> Result<crate::resume::Checkpoint, Box<dyn std::error::Error>> {
    let (session, seq, total, elapsed, payload): (Option<String>, i64, i64, f64, String) = tx
        .query_row(
            "SELECT session_id,seq,total,elapsed,payload FROM resume_state
         WHERE id=1 AND version=1 AND payload IS NOT NULL",
            [],
            |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?, r.get(3)?, r.get(4)?)),
        )?;
    let checkpoint = crate::resume::Checkpoint::parse(&payload)?;
    if seq < 0 || checkpoint.total() != u64::try_from(total)? || checkpoint.elapsed != elapsed {
        return Err("checkpoint disagrees with ledger".into());
    }
    if let Some(session) = session {
        let live: bool = tx.query_row(
            "SELECT EXISTS(SELECT 1 FROM sessions WHERE id=?1 AND source='live')",
            [&session],
            |r| r.get(0),
        )?;
        let latest: Option<(i64, i64)> = tx
            .query_row(
                "SELECT seq,total FROM samples WHERE session_id=?1 ORDER BY seq DESC LIMIT 1",
                [&session],
                |r| Ok((r.get(0)?, r.get(1)?)),
            )
            .optional()?;
        let counted: f64 = tx.query_row(
            "SELECT COALESCE(SUM(seconds),0) FROM daily_time WHERE session_id=?1",
            [&session],
            |r| r.get(0),
        )?;
        if !live
            || latest.unwrap_or_default() != (seq, total)
            || (counted - elapsed).abs() > 1e-6_f64.max(elapsed.abs() * 1e-10)
        {
            return Err("resume anchor is inconsistent".into());
        }
    } else if seq != 0 || total != 0 || elapsed != 0.0 {
        return Err("detached nonempty resume state".into());
    }
    Ok(checkpoint)
}
