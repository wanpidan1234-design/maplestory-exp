#![forbid(unsafe_code)]
use std::error::Error;
use std::io::{self, BufRead, Write};
use std::path::Path;

use maple_exp::{cadence::Forecast, history, ledger::Ledger};
use serde::Deserialize;
use serde_json::{Value, json};

#[derive(Deserialize)]
#[serde(tag = "op", rename_all = "snake_case", deny_unknown_fields)]
enum Event {
    Combat {
        at: f64,
        vitals: Option<maple_exp::combat::Vitals>,
        damage: Vec<maple_exp::combat::Damage>,
    },
    Monsters {
        at: f64,
        bars: Vec<maple_exp::combat::Bar>,
        moving: bool,
        scale: f64,
    },
    Frame {
        at: f64,
        value: u64,
        cap: Option<u64>,
        level: Option<u16>,
        percent: Option<f64>,
    },
    Sample {
        at: f64,
        value: u64,
        cap: Option<u64>,
    },
    Rebase {
        at: f64,
        value: u64,
        cap: Option<u64>,
    },
    Confirm {
        at: f64,
        value: u64,
        cap: Option<u64>,
    },
    Start,
    Pause,
    Freeze,
    Reset,
    End {
        at: f64,
        #[serde(default)]
        estimated: bool,
    },
    Poll {
        at: f64,
        allowed: bool,
        music: bool,
    },
    ClearForecast,
}

#[derive(Default)]
struct Session {
    combat: maple_exp::combat::Combat,
    monsters: maple_exp::combat::Monsters,
    tracker: Ledger,
    flower: Forecast,
    levels: maple_exp::auto_level::AutoLevel,
}

impl Session {
    fn process(&mut self, event: Event) -> Value {
        let mut reminder = None;
        let mut audible = false;
        let (status, gain) = match event {
            Event::Combat { at, vitals, damage } => {
                return json!({"events":self.combat.feed(at,vitals,damage)});
            }
            Event::Monsters {
                at,
                bars,
                moving,
                scale,
            } => return json!({"events":self.monsters.feed(at,bars,moving,scale)}),
            Event::Frame {
                at,
                value,
                cap,
                level,
                percent,
            } => self
                .levels
                .feed(&mut self.tracker, at, value, cap, level, percent),
            Event::Sample { at, value, cap } => self.tracker.sample(at, value, cap, false),
            Event::Rebase { at, value, cap } => self.tracker.sample(at, value, cap, true),
            Event::Confirm { at, value, cap } => match self.tracker.confirm(at, value, cap) {
                Some(delta) => ("confirmed", delta),
                None => ("unconfirmed", 0),
            },
            Event::Pause => {
                self.levels = Default::default();
                self.tracker.pause();
                self.flower.clear();
                ("paused", 0)
            }
            Event::Start => {
                self.tracker.start();
                ("started", 0)
            }
            Event::Freeze => {
                self.levels = Default::default();
                self.tracker.freeze();
                ("frozen", 0)
            }
            Event::Reset => {
                *self = Self::default();
                ("reset", 0)
            }
            Event::End { at, estimated } => {
                self.flower.end(at, estimated);
                ("forecast", 0)
            }
            Event::ClearForecast => {
                self.flower.clear();
                ("cleared", 0)
            }
            Event::Poll { at, allowed, music } => {
                reminder = self.flower.due(at, allowed);
                audible = music && reminder.is_some();
                ("polled", 0)
            }
        };
        json!({"status":status, "mode":self.tracker.mode_name(), "gain":gain, "total":self.tracker.total,
               "windows":self.tracker.rates.windows(), "trend":self.tracker.rates.trend(),
               "reminder":reminder,"audible":audible})
    }
}

fn main() -> Result<(), Box<dyn Error>> {
    let args: Vec<_> = std::env::args().skip(1).collect();
    let stdout = io::stdout();
    let mut output = stdout.lock();
    match args.as_slice() {
        [cmd, file] if cmd == "locate" => {
            let image=image::open(file)?.into_rgb8();
            let region=maple_exp::anchor::Locator::experience()?.field(&image);
            serde_json::to_writer(&mut output,&region)?;
            writeln!(output)?;
        }
        [cmd, runtime, model, files @ ..] if matches!(cmd.as_str(),"ocr"|"level"|"exp") && !files.is_empty() => {
            let mut reader=maple_exp::recognition::Recognizer::open(Path::new(runtime),Path::new(model))?;
            for path in files {
                let pixels=image::open(path)?.into_rgb8();
                if cmd=="exp" {
                    serde_json::to_writer(&mut output,&maple_exp::exp::read(&pixels,&mut reader)?)?;
                } else if cmd=="level" {
                    serde_json::to_writer(&mut output,&maple_exp::level::read(&pixels,&mut reader)?)?;
                } else {
                    serde_json::to_writer(&mut output, &reader.predict(&pixels)?)?;
                }
                writeln!(output)?;
            }
        }
        [cmd, text] if cmd == "quiz" => {
            let bank = maple_exp::bank::Bank::bundled()?;
            serde_json::to_writer(&mut output, &bank.lookup(text, 1.0))?;
            writeln!(output)?;
        }
        [cmd, image_path] if cmd == "hud" => {
            let pixels = image::open(image_path)?.into_rgb8();
            let digits = maple_exp::hud::Hud::bundled()?;
            serde_json::to_writer(&mut output, &digits.read(&pixels))?;
            writeln!(output)?;
        }
        [cmd, dir, start, end] if cmd == "route" => {
            let dir = Path::new(dir);
            let atlas = maple_exp::atlas::Atlas::from_json(
                &std::fs::read(dir.join("maps.json"))?, &std::fs::read(dir.join("navigation.json"))?)?;
            serde_json::to_writer(&mut output, &atlas.route(start.parse()?, end.parse()?))?;
            writeln!(output)?;
        }
        [cmd, db] if cmd == "history" => {
            serde_json::to_writer(&mut output, &history::days(Path::new(db))?)?;
            writeln!(output)?;
        }
        [cmd, rest @ ..] if cmd == "replay" => {
            let mut session = Session::default();
            match rest {
                [] => {}
                [flag, file] if flag == "--resume" => {
                    session.tracker = history::resume(Path::new(file))?.into_ledger();
                }
                _ => return Err("usage: maple-exp replay [--resume history.sqlite3]".into()),
            }
            for (i, line) in io::stdin().lock().lines().enumerate() {
                let line = line?;
                let event = serde_json::from_str(&line).map_err(|e| format!("line {}: {e}",i+1))?;
                serde_json::to_writer(&mut output, &session.process(event))?;
                writeln!(output)?;
            }
        }
        _ => return Err("usage: maple-exp replay | history <db> | quiz <text> | hud <crop.png> | route <atlas-data-dir> <from> <to>".into()),
    }
    Ok(())
}
