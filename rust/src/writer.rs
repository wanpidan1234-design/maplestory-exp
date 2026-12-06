//! Commit a sample, Beijing projections, duration and v1 checkpoint atomically.
use crate::{exp::Reading, history::read_checkpoint, ledger::Ledger};
use rusqlite::{Connection, OptionalExtension, TransactionBehavior, params};
use std::{error::Error, path::Path};

type Result<T> = std::result::Result<T, Box<dyn Error>>;
#[derive(PartialEq)]
struct Anchor {
    session: Option<String>,
    seq: i64,
    saved_at: f64,
}

pub struct Writer {
    db: Connection,
    session: String,
    seq: i64,
    anchor: Option<Anchor>,
    last_elapsed: f64,
    last_wall: Option<f64>,
}

fn anchor(db: &Connection) -> rusqlite::Result<Option<Anchor>> {
    db.query_row(
        "SELECT session_id,seq,saved_at FROM resume_state WHERE id=1",
        [],
        |r| {
            Ok(Anchor {
                session: r.get(0)?,
                seq: r.get(1)?,
                saved_at: r.get(2)?,
            })
        },
    )
    .optional()
}

impl Writer {
    pub fn open(path: &Path) -> Result<(Self, Ledger, f64)> {
        let mut db = Connection::open(path)?;
        db.busy_timeout(std::time::Duration::from_secs(5))?;
        let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
        let objects: i64 = tx.query_row(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table'",
            [],
            |r| r.get(0),
        )?;
        if objects == 0 {
            tx.execute_batch(include_str!("history-schema.sql"))?;
        }
        let saved = anchor(&tx)?;
        let (session, seq, ledger, elapsed) = if let Some(id) =
            saved.as_ref().and_then(|s| s.session.as_ref())
        {
            let checkpoint = read_checkpoint(&tx)?;
            let elapsed = checkpoint.elapsed;
            (
                id.clone(),
                saved.as_ref().unwrap().seq,
                checkpoint.into_ledger(),
                elapsed,
            )
        } else {
            if saved.is_none() {
                let legacy: bool =
                    tx.query_row("SELECT EXISTS(SELECT 1 FROM samples)", [], |r| r.get(0))?;
                if legacy {
                    return Err("history requires legacy checkpoint migration".into());
                }
            } else {
                let clear:bool=tx.query_row("SELECT version=1 AND session_id IS NULL AND seq=0 AND total=0 AND elapsed=0 FROM resume_state WHERE id=1",[],|r|r.get(0))?;
                if !clear {
                    return Err("invalid empty checkpoint".into());
                }
            }
            let id = tx.query_row("SELECT lower(hex(randomblob(16)))", [], |r| r.get(0))?;
            (id, 0, Ledger::default(), 0.0)
        };
        tx.commit()?;
        db.pragma_update(None, "journal_mode", "WAL")?;
        db.pragma_update(None, "synchronous", "FULL")?;
        Ok((
            Self {
                db,
                session,
                seq,
                anchor: saved,
                last_elapsed: elapsed,
                last_wall: None,
            },
            ledger,
            elapsed,
        ))
    }

    pub fn append(
        &mut self,
        wall: f64,
        elapsed: f64,
        reading: &Reading,
        status: &str,
        gain: u64,
        ledger: &Ledger,
    ) -> Result<()> {
        if !elapsed.is_finite() || !wall.is_finite() || elapsed < self.last_elapsed {
            return Err("invalid sample time".into());
        }
        let total = i64::try_from(ledger.total)?;
        let delta = i64::try_from(gain)?;
        let next = self.seq.checked_add(1).ok_or("sample sequence overflow")?;
        let payload = ledger.checkpoint(elapsed);
        let encoded = serde_json::to_string(&payload)?;
        let rates = &payload["rates"];
        let windows = ledger.rates.windows();
        let mask = windows
            .iter()
            .enumerate()
            .fold(0_i64, |mask, (i, w)| mask | (i64::from(w.has_gaps) << i));
        let avg = if elapsed > 0.0 {
            60.0 * ledger.total as f64 / elapsed
        } else {
            0.0
        };
        let tx = self
            .db
            .transaction_with_behavior(TransactionBehavior::Immediate)?;
        if anchor(&tx)? != self.anchor {
            return Err("history writer changed; reload the committed session".into());
        }
        if self.seq == 0 {
            tx.execute("INSERT INTO sessions(id,started,source) VALUES(?1,?2,'live') ON CONFLICT(id) DO NOTHING",params![self.session,wall])?;
        } else {
            let last: (i64, i64) = tx.query_row(
                "SELECT seq,total FROM samples WHERE session_id=?1 ORDER BY seq DESC LIMIT 1",
                [&self.session],
                |r| Ok((r.get(0)?, r.get(1)?)),
            )?;
            if last != (self.seq, total - delta) {
                return Err("sample ledger no longer matches checkpoint".into());
            }
        }
        tx.execute(
            "UPDATE sessions SET ended=NULL WHERE id=?1 AND ended IS NOT NULL",
            [&self.session],
        )?;
        tx.execute("INSERT INTO samples(session_id,seq,timestamp,day,current_exp,gain,total,elapsed,realtime,average,hourly,status,raw,percent,monitor,
                   rate_algorithm,rate_state,rate_half_life,rate_observed_seconds,rate_segment,rolling60,rolling120,rolling300,rolling600,rolling1800,window_algorithm,rate_has_gaps,window_gap_mask)
                   VALUES(?1,?2,?3,strftime('%Y-%m-%d',?3,'unixepoch','+8 hours'),?4,?5,?6,?7,?8,?9,?10,?11,'',?12,'',
                   'time_ewma_v1',?13,30,?14,?15,?16,?17,?18,?19,?20,'observed_window_v1',?21,?22)",
            params![self.session,next,wall,reading.current.map(i64::try_from).transpose()?,delta,total,elapsed,
                ledger.rates.trend(),avg,avg*60.0,status,reading.percent,
                if rates["observed_seconds"].as_f64().unwrap_or_default()>=30.0{"ready"}else{"warming"},
                rates["observed_seconds"].as_f64(),rates["segment"].as_i64(),
                windows[0].per_minute,windows[1].per_minute,windows[2].per_minute,windows[3].per_minute,windows[4].per_minute,
                rates["trend_has_gaps"].as_bool().unwrap_or(false),mask])?;
        let duration = elapsed - self.last_elapsed;
        if duration > 0.0 {
            let start = self.last_wall.unwrap_or(wall);
            let mut cursor = start;
            loop {
                let stop =
                    wall.min((((cursor + 28800.0) / 86400.0).floor() + 1.0) * 86400.0 - 28800.0);
                let t = if wall <= start { wall } else { cursor };
                let seconds = if wall <= start {
                    duration
                } else {
                    duration * (stop - cursor) / (wall - start)
                };
                tx.execute("INSERT INTO daily_time VALUES(?1,strftime('%Y-%m-%d',?2,'unixepoch','+8 hours'),?3)
                    ON CONFLICT(session_id,day) DO UPDATE SET seconds=seconds+excluded.seconds",params![self.session,t,seconds])?;
                tx.execute("INSERT INTO beijing_daily_time VALUES(?1,strftime('%Y-%m-%d',?2,'unixepoch','+8 hours'),?3,0)
                    ON CONFLICT(session_id,day) DO UPDATE SET seconds=seconds+excluded.seconds",params![self.session,t,seconds])?;
                if stop >= wall || wall <= start {
                    break;
                }
                if stop <= cursor {
                    return Err("unrepresentable calendar interval".into());
                }
                cursor = stop;
            }
        }
        tx.execute("INSERT INTO resume_state VALUES(1,1,?1,?2,?3,?4,?5,?6)
                    ON CONFLICT(id) DO UPDATE SET version=1,session_id=excluded.session_id,seq=excluded.seq,
                    total=excluded.total,elapsed=excluded.elapsed,payload=excluded.payload,saved_at=excluded.saved_at",
                   params![self.session,next,total,elapsed,encoded,wall])?;
        tx.commit()?;
        self.seq = next;
        self.last_elapsed = elapsed;
        self.last_wall = Some(wall);
        self.anchor = Some(Anchor {
            session: Some(self.session.clone()),
            seq: next,
            saved_at: wall,
        });
        Ok(())
    }
}
