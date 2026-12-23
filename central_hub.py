import json
import socket
import struct
import threading
import time
import zlib
from typing import Optional
import requests

from models import TelemetryStorage, WeatherReading

# Параметри мережі та географічні координати м. Рівне (варіант 16)
HOST = "0.0.0.0"
PORT = 9016
CITY_NAME = "Рівне"
CITY_LAT = 50.6199
CITY_LON = 26.2516
DANGER_DISTANCE_KM = 10.0

# Довідник кодів погоди WMO (Open-Meteo weather_code)
WMO_WEATHER_CODES = {
    0: "Ясно",
    1: "Переважно ясно",
    2: "Мінлива хмарність",
    3: "Похмуро",
    45: "Туман",
    48: "Туман з інеєм",
    51: "Слабка мряка",
    53: "Помірна мряка",
    55: "Сильна мряка",
    61: "Невеликий дощ",
    63: "Помірний дощ",
    65: "Сильний дощ",
    71: "Невеликий сніг",
    73: "Помірний сніг",
    75: "Сильний сніг",
    80: "Невеликі зливи",
    81: "Помірні зливи",
    82: "Сильні зливи",
    95: "ГРОЗА (слабка або помірна)",
    96: "ГРОЗА зі слабким градом",
    99: "ГРОЗА із сильним градом",
}
STORM_CODES = {95, 96, 99}

storage = TelemetryStorage("telemetry_log.csv")


def recv_exact(sock: socket.socket, n: int) -> Optional[bytes]:
    """Зчитує рівно n байтів із TCP-потоку або повертає None при закритті з'єднання."""
    chunks = bytearray()
    while len(chunks) < n:
        chunk = sock.recv(n - len(chunks))
        if not chunk:
            return None
        chunks.extend(chunk)
    return bytes(chunks)


def fetch_open_meteo_weather(lat: float, lon: float) -> Optional[dict]:
    """Отримання поточних метеоданих і weather_code через REST API Open-Meteo."""
    url = "https://api.open-meteo.com/v1/forecast"
    params = {
        "latitude": lat,
        "longitude": lon,
        "current": "temperature_2m,relative_humidity_2m,surface_pressure,weather_code",
        "timezone": "auto",
    }
    try:
        response = requests.get(url, params=params, timeout=5.0)
        response.raise_for_status()
        data = response.json()
        current = data.get("current", {})
        wcode = current.get("weather_code", -1)
        return {
            "temperature": current.get("temperature_2m"),
            "humidity": current.get("relative_humidity_2m"),
            "pressure": round(current.get("surface_pressure", 0.0) * 0.750062, 1),
            "weather_code": wcode,
            "weather_desc": WMO_WEATHER_CODES.get(wcode, f"Код WMO {wcode}"),
            "is_storm": wcode in STORM_CODES,
        }
    except requests.RequestException as e:
        print(f"[API ERROR] Помилка запиту до Open-Meteo: {e}")
        return None


def trigger_emergency_push(reading: WeatherReading) -> None:
    """Генерація аварійного push-сповіщення у консоль при наближенні грози < 10 км."""
    print(
        "\n" + "!" * 65 + "\n"
        f"[АВАРІЙНЕ PUSH-СПОВІЩЕННЯ] Наближення грозового фронту!\n"
        f"  Сенсор: {reading.sensor_id} | Час: {reading.timestamp}\n"
        f"  Відстань до грози: {reading.dist_km:.1f} км (< {DANGER_DISTANCE_KM} км)\n"
        f"  Зафіксовано ударів блискавки: {reading.lightning_count}\n"
        + "!" * 65 + "\n"
    )


def handle_client(client_socket: socket.socket, address: tuple) -> None:
    """Обробка TCP-клієнта в окремому потоці з розпакуванням zlib."""
    print(f"[+] Нове підключення: {address}")

    with client_socket:
        while True:
            try:
                header = recv_exact(client_socket, 4)
                if header is None:
                    break

                (payload_len,) = struct.unpack("!I", header)
                if payload_len == 0 or payload_len > 1_048_576:
                    print(f"[WARN] Некоректний розмір пакета ({payload_len} B) від {address}")
                    break

                compressed_data = recv_exact(client_socket, payload_len)
                if compressed_data is None:
                    break

                # Декомпресія zlib та парсинг JSON
                raw_json_str = zlib.decompress(compressed_data).decode("utf-8")
                raw_json = json.loads(raw_json_str)

                reading = WeatherReading(
                    sensor_id=str(raw_json["sensor_id"]),
                    timestamp=str(raw_json["timestamp"]),
                    temperature=float(raw_json["temperature"]),
                    humidity=float(raw_json["humidity"]),
                    pressure=float(raw_json["pressure"]),
                    lightning_count=int(raw_json["lightning_count"]),
                    dist_km=float(raw_json["dist_km"]),
                )

                if storage.save_reading(reading):
                    print(
                        f"[STORED] {reading.sensor_id} ({payload_len}B zlib) | "
                        f"T={reading.temperature}°C, блискавки={reading.lightning_count}, "
                        f"відстань={reading.dist_km} км"
                    )
                    # Перевірка умови аварійного сповіщення (< 10 км)
                    if reading.dist_km < DANGER_DISTANCE_KM and reading.lightning_count > 0:
                        trigger_emergency_push(reading)
                else:
                    print(f"[REJECTED] Невалідні показники від {reading.sensor_id}: {reading}")

            except (zlib.error, UnicodeDecodeError) as err:
                print(f"[WARN] Помилка декомпресії/декодування від {address}: {err}")
            except (json.JSONDecodeError, KeyError, ValueError, TypeError) as err:
                print(f"[WARN] Помилка обробки JSON-пакета від {address}: {err}")
            except (ConnectionResetError, OSError):
                break

    print(f"[-] Клієнта {address} відключено.")


def periodic_storm_monitoring() -> None:
    """Фоновий потік: періодичний моніторинг грозового фронту через Open-Meteo (Рівне)."""
    while True:
        time.sleep(12)
        api_data = fetch_open_meteo_weather(CITY_LAT, CITY_LON)
        recent_records = storage.get_latest_readings()

        if not api_data:
            continue

        print("\n" + "=" * 65)
        print(f"--- ЗВЕДЕНИЙ ЗВІТ МОНІТОРИНГУ ГРОЗОВОГО ФРОНТУ ({CITY_NAME}) ---")
        print(
            f"Open-Meteo API ({CITY_NAME}) : T={api_data['temperature']}°C, "
            f"H={api_data['humidity']}%, P={api_data['pressure']} мм"
        )
        print(
            f"Weathercode WMO         : {api_data['weather_code']} — {api_data['weather_desc']} "
            f"({'ГРОЗОВИЙ ФРОНТ!' if api_data['is_storm'] else 'грози за API немає'})"
        )

        if recent_records:
            slice_records = recent_records[-5:]
            avg_temp = sum(r.temperature for r in slice_records) / len(slice_records)
            total_strikes = sum(r.lightning_count for r in slice_records)
            min_dist = min(r.dist_km for r in slice_records)
            diff = avg_temp - (api_data["temperature"] or 0.0)

            print(
                f"Локальні сенсори (ост. {len(slice_records)}) : "
                f"avg T={avg_temp:.2f}°C (відхилення {diff:+.2f}°C)"
            )
            print(
                f"Локальна грозова активн.: ударів={total_strikes}, "
                f"мін. відстань={min_dist:.1f} км"
            )
        else:
            print("Локальні сенсори        : даних поки немає.")
        print("=" * 65 + "\n")


def start_server() -> None:
    api_thread = threading.Thread(target=periodic_storm_monitoring, daemon=True)
    api_thread.start()

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server_socket:
        server_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server_socket.bind((HOST, PORT))
        server_socket.listen(5)
        server_socket.settimeout(1.0)  # Для коректної зупинки через Ctrl+C у Windows
        print(f"[*] Центральний шлюз запущено на {HOST}:{PORT} (TCP + zlib, м. {CITY_NAME})")

        try:
            while True:
                try:
                    client_sock, addr = server_socket.accept()
                    t = threading.Thread(target=handle_client, args=(client_sock, addr), daemon=True)
                    t.start()
                except socket.timeout:
                    continue
        except KeyboardInterrupt:
            print("\n[!] Зупинка центрального шлюзу.")


if __name__ == "__main__":
    start_server()