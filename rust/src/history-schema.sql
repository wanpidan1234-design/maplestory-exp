-- Empty v1 history database as created by main f28b16c.
CREATE TABLE sessions(id TEXT PRIMARY KEY, started REAL NOT NULL, ended REAL, source TEXT NOT NULL);

CREATE TABLE samples(
          id INTEGER PRIMARY KEY, session_id TEXT NOT NULL, seq INTEGER NOT NULL,
          timestamp REAL NOT NULL, day TEXT NOT NULL, current_exp INTEGER, gain INTEGER NOT NULL,
          total INTEGER NOT NULL, elapsed REAL NOT NULL, realtime REAL, average REAL, hourly REAL,
          status TEXT, raw TEXT, percent REAL, monitor TEXT, rate_algorithm TEXT NOT NULL DEFAULT 'rolling60_v1', rate_state TEXT, rate_half_life REAL, rate_observed_seconds REAL, rate_segment INTEGER, rolling60 REAL, rolling120 REAL, rolling300 REAL, rolling600 REAL, rolling1800 REAL, window_algorithm TEXT, rate_has_gaps INTEGER NOT NULL DEFAULT 0, window_gap_mask INTEGER NOT NULL DEFAULT 0, UNIQUE(session_id,seq));

CREATE INDEX samples_day ON samples(day,timestamp);

CREATE INDEX samples_session_time ON samples(session_id,timestamp,id);

CREATE TABLE daily_time(session_id TEXT NOT NULL,day TEXT NOT NULL,seconds REAL NOT NULL,PRIMARY KEY(session_id,day));

CREATE TABLE imports(digest TEXT PRIMARY KEY,path TEXT NOT NULL);

CREATE TABLE resume_state(
          id INTEGER PRIMARY KEY CHECK(id=1),version INTEGER NOT NULL,
          session_id TEXT,seq INTEGER NOT NULL,total INTEGER NOT NULL,
          elapsed REAL NOT NULL,payload TEXT,saved_at REAL NOT NULL);

CREATE TABLE history_calendar_meta(version INTEGER PRIMARY KEY);

CREATE TABLE beijing_session_days(
            session_id TEXT NOT NULL, day TEXT NOT NULL, gain INTEGER NOT NULL,
            first REAL NOT NULL, last REAL NOT NULL, samples INTEGER NOT NULL, last_id INTEGER NOT NULL,
            PRIMARY KEY(session_id,day));

CREATE INDEX beijing_session_days_day ON beijing_session_days(day);

CREATE INDEX samples_timestamp ON samples(timestamp,id);

CREATE TABLE beijing_daily_time(
            session_id TEXT NOT NULL,day TEXT NOT NULL,seconds REAL NOT NULL,
            estimated INTEGER NOT NULL DEFAULT 0,PRIMARY KEY(session_id,day));

CREATE TRIGGER beijing_sample_insert AFTER INSERT ON samples BEGIN
            INSERT INTO beijing_session_days VALUES(NEW.session_id,
                strftime('%Y-%m-%d',NEW.timestamp,'unixepoch','+8 hours'),NEW.gain,NEW.timestamp,NEW.timestamp,1,NEW.id)
            ON CONFLICT(session_id,day) DO UPDATE SET gain=gain+NEW.gain,
                first=MIN(first,NEW.timestamp),last=MAX(last,NEW.timestamp),samples=samples+1,last_id=MAX(last_id,NEW.id);
        END;

INSERT INTO history_calendar_meta VALUES(1);
