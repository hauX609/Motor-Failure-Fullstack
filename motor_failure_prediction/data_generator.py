import sqlite3
import random
import time
import os
import joblib
from datetime import datetime
import sys
import logging
from typing import Dict, List, Tuple, Optional

# Configuration constants
DB_FILE = "motors.db"
SLEEP_INTERVAL = 5  # seconds between readings
BATCH_SIZE = 10  # number of readings to batch before commit
REPAIR_THRESHOLD = 50  # time steps before auto-repair
MAX_CONSECUTIVE_ERRORS = 10
HEALTH_THRESHOLDS = {'CRITICAL': 30, 'DEGRADING': 70}
MOTOR_SYNC_EVERY_CYCLES = 3
APP_ENV = os.getenv('APP_ENV', 'development').strip().lower()
ENFORCE_STATUS_FLOOR = os.getenv('ENFORCE_STATUS_FLOOR', 'true' if APP_ENV == 'production' else 'false').strip().lower() == 'true'
STATUS_FLOOR_CRITICAL = int(os.getenv('STATUS_FLOOR_CRITICAL', '2'))
STATUS_FLOOR_DEGRADING = int(os.getenv('STATUS_FLOOR_DEGRADING', '3'))

# Set up logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('motor_simulator.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

class MotorState:
    """Enum-like class for motor states."""
    HEALTHY = 'Optimal'
    DEGRADING = 'Degrading'
    CRITICAL = 'Critical'

class MotorSimulator:
    """Manages the cyclical state and data generation for a single motor."""

    # Define sensor parameter order to ensure consistency
    SENSOR_PARAMS = [
        'setting1', 'setting2', 'setting3',
        's1', 's2', 's3', 's4', 's5', 's6', 's7', 's8', 's9',
        's10', 's11', 's12', 's13', 's14', 's15', 's16', 's17',
        's18', 's19', 's20', 's21'
    ]

    # Real, model-validated 50-step sensor trajectories for each status,
    # generated once via gradient-based counterfactual synthesis starting
    # from a genuine training sequence and nudging it until the actual
    # trained model confidently classifies it as the target status (see
    # demo_reference_sequences.pkl / bootstrap_service.py for the full
    # rationale). generate_reading() cycles through the row matching the
    # motor's current MotorState with small proportional jitter -- an
    # earlier version built readings from arbitrary flat per-sensor base
    # values in a normalized [0, 1] space, which (even after correcting
    # unit scale) was an unrealistic combination the model had never seen,
    # and collapsed every prediction to Critical/100% confidence regardless
    # of the motor's actual simulated health.
    _REFERENCE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'demo_reference_sequences.pkl')
    REFERENCE_SEQUENCES = joblib.load(_REFERENCE_PATH)

    # Small jitter per sensor, proportional to its real value range, applied
    # on top of the reference row so readings aren't bit-for-bit identical
    # every time the simulator cycles back to the same reference index.
    SENSOR_RANGES = {
        'setting1': (-0.0087, 42.0080), 'setting2': (-0.0006, 0.8420),
        'setting3': (60.0000, 100.0000),
        's1': (445.0000, 518.6700), 's2': (535.4800, 645.1100),
        's3': (1242.6700, 1616.9100), 's4': (1023.7700, 1441.4900),
        's5': (3.9100, 14.6200), 's6': (5.6700, 21.6100),
        's7': (136.1700, 570.8100), 's8': (1914.7200, 2388.6400),
        's9': (7984.5100, 9244.5900), 's10': (0.9300, 1.3200),
        's11': (36.0400, 48.5300), 's12': (128.3100, 537.4900),
        's13': (2027.5700, 2390.4900), 's14': (7845.7800, 8293.7200),
        's15': (8.1563, 11.0669), 's16': (0.0200, 0.0300),
        's17': (302.0000, 400.0000), 's18': (1915.0000, 2388.0000),
        's19': (84.9300, 100.0000), 's20': (10.1600, 39.8900),
        's21': (6.0105, 23.9505),
    }

    def __init__(self, motor_id: str, initial_status: Optional[str] = None,
                 last_reading: Optional[List[float]] = None):
        self.motor_id = motor_id
        self.state = self._normalize_status(initial_status)
        self.health = self._initial_health_for_state(self.state)
        self.time_step = self._resume_time_step(self.state, last_reading)
        self.time_in_critical = 0
        self.repair_count = 0
        self.last_state_change = datetime.now()

        logger.info(f"Initialized simulator for motor {motor_id} with state={self.state} health={self.health:.1f}")

    @classmethod
    def _resume_time_step(cls, state: str, last_reading: Optional[List[float]]) -> int:
        """Find the reference-sequence index closest to an existing last
        reading, so a newly (re)started simulator continues the cycle where
        the DB's existing history left off instead of always restarting at
        index 0. Without this, a motor seeded with baseline/demo history
        (which fills the full reference cycle) followed by a freshly
        restarted simulator jumping back to index 0 created a visible
        discontinuity in the sliding window used for predictions."""
        if not last_reading:
            return 0
        reference_rows = cls.REFERENCE_SEQUENCES.get(state, cls.REFERENCE_SEQUENCES['Optimal'])
        ranges = [cls.SENSOR_RANGES[p] for p in cls.SENSOR_PARAMS]
        best_idx, best_dist = 0, float('inf')
        for idx, ref_row in enumerate(reference_rows):
            dist = sum(
                ((a - b) / (hi - lo)) ** 2
                for a, b, (lo, hi) in zip(last_reading, ref_row, ranges)
            )
            if dist < best_dist:
                best_idx, best_dist = idx, dist
        return (best_idx + 1) % len(reference_rows)

    @staticmethod
    def _normalize_status(status: Optional[str]) -> str:
        raw = str(status or '').strip().lower()
        if raw in {'critical'}:
            return MotorState.CRITICAL
        if raw in {'degrading', 'warning'}:
            return MotorState.DEGRADING
        return MotorState.HEALTHY

    @staticmethod
    def _initial_health_for_state(state: str) -> float:
        if state == MotorState.CRITICAL:
            return random.uniform(18.0, 28.0)
        if state == MotorState.DEGRADING:
            return random.uniform(42.0, 62.0)
        return random.uniform(82.0, 98.0)

    def _update_state(self) -> bool:
        """Update the state based on current health. Returns True if state changed."""
        old_state = self.state
        
        if self.health < HEALTH_THRESHOLDS['CRITICAL']:
            if self.state != MotorState.CRITICAL:
                self.time_in_critical = 0  # Reset timer when entering critical
                self.last_state_change = datetime.now()
            self.state = MotorState.CRITICAL
        elif self.health < HEALTH_THRESHOLDS['DEGRADING']:
            if self.state != MotorState.DEGRADING:
                self.last_state_change = datetime.now()
            self.state = MotorState.DEGRADING
            self.time_in_critical = 0
        else:
            if self.state != MotorState.HEALTHY:
                self.last_state_change = datetime.now()
            self.state = MotorState.HEALTHY
            self.time_in_critical = 0
        
        state_changed = old_state != self.state
        if state_changed:
            logger.info(f"Motor {self.motor_id} state changed: {old_state} → {self.state} (Health: {self.health:.1f}%)")
        
        return state_changed

    def _simulate_repair(self) -> None:
        """Simulate motor repair and reset to healthy state."""
        logger.warning(f"🔧 Simulating repair for {self.motor_id} (repair #{self.repair_count + 1})")
        self.health = random.uniform(85.0, 100.0)  # Don't always repair to 100%
        self.time_in_critical = 0
        self.repair_count += 1
        self.last_state_change = datetime.now()
        self._update_state()

    def force_state(self, target_state: str) -> bool:
        """Force simulator to a target health band to maintain baseline status mix."""
        previous = self.state
        if target_state == MotorState.CRITICAL:
            self.health = random.uniform(18.0, 28.0)
        elif target_state == MotorState.DEGRADING:
            self.health = random.uniform(42.0, 62.0)
        else:
            self.health = random.uniform(82.0, 98.0)
        self._update_state()
        return self.state != previous

    def advance_time_step(self) -> None:
        """Advance the simulation by one time step."""
        self.time_step += 1
        
        # Handle critical state repairs
        if self.state == MotorState.CRITICAL:
            self.time_in_critical += 1
            if self.time_in_critical > REPAIR_THRESHOLD:
                self._simulate_repair()
                return
        
        # Degrade health over time with some randomness
        if self.state == MotorState.HEALTHY:
            degradation = random.uniform(0.02, 0.08)
        elif self.state == MotorState.DEGRADING:
            degradation = random.uniform(0.08, 0.15)
        else:  # CRITICAL
            degradation = random.uniform(0.1, 0.2)
        
        # Add occasional random failures
        if random.random() < 0.001:  # 0.1% chance of sudden degradation
            degradation *= random.uniform(5, 10)
            logger.warning(f"Sudden degradation event for motor {self.motor_id}")
        
        self.health = max(0, self.health - degradation)
        self._update_state()

    def generate_reading(self) -> List[float]:
        """Generate a new sensor reading based on the current health and state."""
        reference_rows = self.REFERENCE_SEQUENCES.get(self.state, self.REFERENCE_SEQUENCES['Optimal'])
        row = reference_rows[self.time_step % len(reference_rows)]

        # Small per-sensor jitter, proportional to that sensor's real value
        # range, so repeated cycles through the 50-row reference aren't
        # bit-for-bit identical. Kept small (≤0.5% of range) since the
        # reference rows are already model-validated for this exact status --
        # bigger jitter risks pushing the point back off the manifold the
        # model actually recognizes.
        reading = []
        for param, value in zip(self.SENSOR_PARAMS, row):
            lo, hi = self.SENSOR_RANGES[param]
            jitter = random.uniform(-0.005, 0.005) * (hi - lo)
            reading.append(float(value) + jitter)

        return reading

    def get_status_summary(self) -> Dict[str, any]:
        """Get a summary of the motor's current status."""
        return {
            'motor_id': self.motor_id,
            'health': round(self.health, 1),
            'state': self.state,
            'time_step': self.time_step,
            'time_in_critical': self.time_in_critical,
            'repair_count': self.repair_count,
            'last_state_change': self.last_state_change.isoformat()
        }

class DatabaseManager:
    """Handles database operations with batching and error recovery."""
    
    def __init__(self, db_file: str):
        self.db_file = db_file
        self.pending_readings = []
        
    def get_active_motors(self) -> List[Tuple[str, str]]:
        """Retrieve active motor IDs and their latest statuses from the database."""
        try:
            with sqlite3.connect(self.db_file) as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT motor_id, latest_status FROM motors WHERE active = 1 ORDER BY motor_id")
                return [(row[0], row[1] or 'Optimal') for row in cursor.fetchall()]
        except sqlite3.Error as e:
            logger.error(f"Error retrieving active motors: {e}")
            return []

    def get_last_reading(self, motor_id: str, sensor_params: List[str]) -> Optional[List[float]]:
        """Retrieve a motor's most recent sensor reading, if any."""
        try:
            with sqlite3.connect(self.db_file) as conn:
                cursor = conn.cursor()
                columns = ", ".join(sensor_params)
                cursor.execute(
                    f"SELECT {columns} FROM sensor_readings WHERE motor_id = ? ORDER BY timestamp DESC LIMIT 1",
                    (motor_id,),
                )
                row = cursor.fetchone()
                return list(row) if row else None
        except sqlite3.Error as e:
            logger.error(f"Error retrieving last reading for motor {motor_id}: {e}")
            return None

    def add_reading(self, motor_id: str, reading: List[float]) -> None:
        """Add a reading to the pending batch."""
        timestamp = datetime.now().isoformat()
        values = (motor_id, timestamp) + tuple(reading)
        self.pending_readings.append(values)

    def commit_batch(self) -> bool:
        """Commit all pending readings to the database."""
        if not self.pending_readings:
            return True
            
        try:
            with sqlite3.connect(self.db_file) as conn:
                cursor = conn.cursor()
                sql = """
                    INSERT INTO sensor_readings
                    (motor_id, timestamp, setting1, setting2, setting3, s1, s2, s3, s4, s5, s6, s7, s8, s9,
                     s10, s11, s12, s13, s14, s15, s16, s17, s18, s19, s20, s21)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """
                cursor.executemany(sql, self.pending_readings)
                conn.commit()
                
                readings_count = len(self.pending_readings)
                logger.debug(f"Successfully committed {readings_count} readings to database")
                self.pending_readings.clear()
                return True
                
        except sqlite3.Error as e:
            logger.error(f"Error committing batch to database: {e}")
            return False

    def update_motor_status(self, motor_id: str, status: str) -> bool:
        """Update the latest status of a motor."""
        try:
            with sqlite3.connect(self.db_file) as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "UPDATE motors SET latest_status = ? WHERE motor_id = ?",
                    (status, motor_id)
                )
                conn.commit()
                return True
        except sqlite3.Error as e:
            logger.error(f"Error updating motor status: {e}")
            return False

    def create_alert(self, motor_id: str, severity: str, message: str, acknowledged: int = 0) -> bool:
        """Insert alert row for motor transitions."""
        try:
            with sqlite3.connect(self.db_file) as conn:
                cursor = conn.cursor()
                cursor.execute(
                    """
                    INSERT INTO alerts (motor_id, timestamp, severity, message, acknowledged)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (motor_id, datetime.now().isoformat(), severity, message, int(bool(acknowledged))),
                )
                conn.commit()
                return True
        except sqlite3.Error as e:
            logger.error(f"Error inserting alert for motor {motor_id}: {e}")
            return False

def main():
    """Main loop to run the motor simulators and insert data."""
    try:
        # Initialize database manager
        db_manager = DatabaseManager(DB_FILE)
        motors = db_manager.get_active_motors()
        motor_ids = [motor_id for motor_id, _ in motors]
        
        if not motor_ids:
            logger.error("No motors found. Please run database_setup.py first.")
            return

        # Initialize simulators, resuming each from wherever its existing
        # reading history (e.g. baseline/demo seed data) left off
        simulators = {
            motor_id: MotorSimulator(
                motor_id, status,
                last_reading=db_manager.get_last_reading(motor_id, MotorSimulator.SENSOR_PARAMS),
            )
            for motor_id, status in motors
        }
        
        logger.info(f"Starting motor simulation with {len(motor_ids)} motors")
        logger.info(f"Batch size: {BATCH_SIZE}, Sleep interval: {SLEEP_INTERVAL}s")
        logger.info(
            "Status floor enforcement: enabled=%s critical=%s degrading=%s",
            ENFORCE_STATUS_FLOOR,
            STATUS_FLOOR_CRITICAL,
            STATUS_FLOOR_DEGRADING,
        )
        print(f"🚀 Monitoring {len(motor_ids)} motors. Press CTRL+C to stop.\n")
        
        consecutive_errors = 0
        cycle_count = 0
        
        while True:
            cycle_count += 1
            batch_success = True
            status_updates = []

            # Sync simulator set with active motors so add/delete is picked up live.
            if cycle_count % MOTOR_SYNC_EVERY_CYCLES == 1:
                current_motor_status = {motor_id: status for motor_id, status in db_manager.get_active_motors()}
                current_motor_ids = set(current_motor_status.keys())
                sim_motor_ids = set(simulators.keys())

                added_motors = current_motor_ids - sim_motor_ids
                removed_motors = sim_motor_ids - current_motor_ids

                for motor_id in sorted(added_motors):
                    simulators[motor_id] = MotorSimulator(
                        motor_id, current_motor_status.get(motor_id),
                        last_reading=db_manager.get_last_reading(motor_id, MotorSimulator.SENSOR_PARAMS),
                    )
                    logger.info(f"➕ Added simulator for new motor: {motor_id}")

                for motor_id in sorted(removed_motors):
                    simulators.pop(motor_id, None)
                    logger.info(f"➖ Removed simulator for inactive/deleted motor: {motor_id}")

                if not simulators:
                    logger.warning("No active motors available. Waiting for new motors...")
                    time.sleep(SLEEP_INTERVAL)
                    continue

            if ENFORCE_STATUS_FLOOR and simulators:
                sorted_ids = sorted(simulators.keys())
                critical_count = max(0, min(STATUS_FLOOR_CRITICAL, len(sorted_ids)))
                degrading_count = max(0, min(STATUS_FLOOR_DEGRADING, len(sorted_ids) - critical_count))

                critical_ids = sorted_ids[:critical_count]
                degrading_ids = sorted_ids[critical_count:critical_count + degrading_count]

                for motor_id in critical_ids:
                    changed = simulators[motor_id].force_state(MotorState.CRITICAL)
                    if changed:
                        db_manager.create_alert(
                            motor_id,
                            'Critical',
                            'Critical floor enforced to preserve operational risk visibility.',
                            0,
                        )

                for motor_id in degrading_ids:
                    changed = simulators[motor_id].force_state(MotorState.DEGRADING)
                    if changed:
                        db_manager.create_alert(
                            motor_id,
                            'Degrading',
                            'Degrading floor enforced to preserve maintenance visibility.',
                            0,
                        )
            
            # Generate readings for all motors
            for motor_id, simulator in list(simulators.items()):
                try:
                    previous_state = simulator.state

                    # Advance simulation state
                    simulator.advance_time_step()
                    
                    # Generate and store reading
                    reading = simulator.generate_reading()
                    db_manager.add_reading(motor_id, reading)
                    
                    # Track status changes
                    status_updates.append((motor_id, simulator.state))

                    if simulator.state != previous_state:
                        if simulator.state == MotorState.CRITICAL:
                            db_manager.create_alert(
                                motor_id,
                                'Critical',
                                'Critical transition detected by simulator. Immediate inspection recommended.',
                                0,
                            )
                        elif simulator.state == MotorState.DEGRADING:
                            db_manager.create_alert(
                                motor_id,
                                'Degrading',
                                'Degrading transition detected by simulator. Schedule maintenance window.',
                                0,
                            )
                        else:
                            db_manager.create_alert(
                                motor_id,
                                'Optimal',
                                'Info: motor recovered to optimal operating range.',
                                1,
                            )
                    
                except Exception as e:
                    logger.error(f"Error processing motor {motor_id}: {e}")
                    batch_success = False
            
            # Commit batch to database
            if len(db_manager.pending_readings) >= BATCH_SIZE or cycle_count % 10 == 0:
                if not db_manager.commit_batch():
                    batch_success = False
            
            # Update motor statuses
            for motor_id, status in status_updates:
                db_manager.update_motor_status(motor_id, status)
            
            # Display current status
            if cycle_count % 5 == 0:  # Show status every 5 cycles
                print(f"\n[{datetime.now().strftime('%H:%M:%S')}] Cycle {cycle_count}")
                for motor_id, sim in simulators.items():
                    status_icon = {
                        MotorState.HEALTHY: "✅",
                        MotorState.DEGRADING: "⚠️",
                        MotorState.CRITICAL: "🚨"
                    }[sim.state]
                    print(f"  {status_icon} {motor_id}: {sim.health:.1f}% ({sim.state})")
            
            # Handle consecutive errors
            if not batch_success:
                consecutive_errors += 1
                logger.warning(f"Batch failed (consecutive errors: {consecutive_errors})")
                if consecutive_errors >= MAX_CONSECUTIVE_ERRORS:
                    logger.error(f"Too many consecutive errors ({consecutive_errors}). Stopping generator.")
                    break
            else:
                consecutive_errors = 0
            
            time.sleep(SLEEP_INTERVAL)
            
    except KeyboardInterrupt:
        logger.info("🛑 Data generator stopped by user")
        print("\n🛑 Stopping simulator...")
    except Exception as e:
        logger.error(f"Unexpected error: {e}")
    finally:
        # Final commit of any pending readings
        if 'db_manager' in locals():
            db_manager.commit_batch()
        logger.info("Motor simulator shutdown complete")

if __name__ == '__main__':
    main()