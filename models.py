import csv
import threading
from dataclasses import dataclass
from typing import List


@dataclass
class WeatherReading:
    sensor_id: str
    timestamp: str
    temperature: float
    humidity: float
    pressure: float
    lightning_count: int
    dist_km: float

    def is_valid(self) -> bool:
        """Перевірка фізичної коректності показників (варіант 16)."""
        if not (-60.0 <= self.temperature <= 60.0):
            return False
        if not (0.0 <= self.humidity <= 100.0):
            return False
        if not (600.0 <= self.pressure <= 850.0):
            return False
        # Специфічна валідація варіанта 16:
        # відкидання від'ємних лічильників та перевірка dist_km > 0
        if self.lightning_count < 0:
            return False
        if self.dist_km <= 0.0:
            return False
        return True


class TelemetryStorage:
    def __init__(self, filename: str = "telemetry_log.csv"):
        self.filename = filename
        self.lock = threading.Lock()
        self._init_file()

    def _init_file(self) -> None:
        """Створення заголовків CSV-файлу при першому запуску."""
        with self.lock:
            try:
                with open(self.filename, mode="x", newline="", encoding="utf-8") as f:
                    writer = csv.writer(f)
                    writer.writerow([
                        "sensor_id",
                        "timestamp",
                        "temperature",
                        "humidity",
                        "pressure",
                        "lightning_count",
                        "dist_km",
                    ])
            except FileExistsError:
                pass

    def save_reading(self, reading: WeatherReading) -> bool:
        """Потокобезпечний запис валідного показника у CSV-файл."""
        if not reading.is_valid():
            return False

        with self.lock:
            with open(self.filename, mode="a", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow([
                    reading.sensor_id,
                    reading.timestamp,
                    reading.temperature,
                    reading.humidity,
                    reading.pressure,
                    reading.lightning_count,
                    reading.dist_km,
                ])
        return True

    def get_latest_readings(self) -> List[WeatherReading]:
        """Потокобезпечне зчитування всіх накопичених записів із CSV."""
        readings: List[WeatherReading] = []
        with self.lock:
            try:
                with open(self.filename, mode="r", encoding="utf-8") as f:
                    reader = csv.DictReader(f)
                    for row in reader:
                        readings.append(
                            WeatherReading(
                                sensor_id=row["sensor_id"],
                                timestamp=row["timestamp"],
                                temperature=float(row["temperature"]),
                                humidity=float(row["humidity"]),
                                pressure=float(row["pressure"]),
                                lightning_count=int(row["lightning_count"]),
                                dist_km=float(row["dist_km"]),
                            )
                        )
            except FileNotFoundError:
                pass
        return readings