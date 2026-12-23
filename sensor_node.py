import argparse
import json
import random
import socket
import struct
import time
import zlib
from datetime import datetime


def send_compressed_packet(sock: socket.socket, raw_bytes: bytes) -> int:
    """Стискає дані через zlib та відправляє з 4-байтовим префіксом довжини."""
    compressed = zlib.compress(raw_bytes)
    header = struct.pack("!I", len(compressed))
    sock.sendall(header + compressed)
    return len(compressed)


def run_sensor(
    sensor_id: str,
    host: str,
    port: int,
    interval: float,
    demo_errors: bool = False,
) -> None:
    print(f"[*] Сенсор {sensor_id} запущено. Підключення до {host}:{port} (TCP + zlib)...")
    errors_sent = False

    while True:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as client_socket:
                client_socket.connect((host, port))
                print(f"[+] Сенсор {sensor_id} підключено до центрального шлюзу.")

                # Опційна демонстрація граничних станів (п. 5.4 лабораторної)
                if demo_errors and not errors_sent:
                    # 1) Невалідні фізичні дані (від'ємний лічильник та dist_km <= 0)
                    invalid_data = {
                        "sensor_id": sensor_id,
                        "timestamp": datetime.now().isoformat(timespec="seconds"),
                        "temperature": 125.0,
                        "humidity": 60.0,
                        "pressure": 750.0,
                        "lightning_count": -3,
                        "dist_km": -2.5,
                    }
                    send_compressed_packet(client_socket, json.dumps(invalid_data).encode("utf-8"))
                    print(f"[TEST] Надіслано некоректні дані для перевірки is_valid().")
                    time.sleep(1.0)

                    # 2) Пошкоджений JSON (без закриваючої дужки)
                    broken_json = b'{"sensor_id": "BROKEN", "temperature": 20.5'
                    send_compressed_packet(client_socket, broken_json)
                    print(f"[TEST] Надіслано пошкоджений JSON для перевірки JSONDecodeError.")
                    errors_sent = True
                    time.sleep(1.0)

                while True:
                    # Імітація метеопараметрів і грозової активності
                    lightning_count = random.choices(
                        [0, 1, 2, 3, 5, 8],
                        weights=[25, 25, 20, 15, 10, 5],
                    )[0]
                    # Періодично генеруємо відстань < 10 км для тесту аварійного сповіщення
                    dist_km = round(random.uniform(2.5, 25.0), 1)

                    reading_data = {
                        "sensor_id": sensor_id,
                        "timestamp": datetime.now().isoformat(timespec="seconds"),
                        "temperature": round(random.uniform(14.0, 27.0), 2),
                        "humidity": round(random.uniform(55.0, 95.0), 1),
                        "pressure": round(random.uniform(730.0, 760.0), 1),
                        "lightning_count": lightning_count,
                        "dist_km": dist_km,
                    }

                    raw_bytes = json.dumps(reading_data).encode("utf-8")
                    compressed_size = send_compressed_packet(client_socket, raw_bytes)

                    print(
                        f"[{sensor_id}] Надіслано ({len(raw_bytes)}B -> {compressed_size}B zlib): "
                        f"T={reading_data['temperature']}°C, H={reading_data['humidity']}%, "
                        f"P={reading_data['pressure']} мм, блискавок={lightning_count}, "
                        f"відстань={dist_km} км"
                    )

                    time.sleep(interval)

        except (ConnectionRefusedError, ConnectionResetError, BrokenPipeError, OSError):
            print(f"[-] [{sensor_id}] Сервер недоступний. Повторна спроба через 3 с...")
            time.sleep(3)
        except KeyboardInterrupt:
            print(f"\n[!] Зупинка сенсора {sensor_id}.")
            break


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Клієнтський вузол грозового сенсора (варіант 16)")
    parser.add_argument("--id", type=str, default="StormSensor-01", help="Унікальний ID сенсора")
    parser.add_argument("--host", type=str, default="127.0.0.1", help="IP-адреса центрального вузла")
    parser.add_argument("--port", type=int, default=9016, help="TCP-порт шлюзу (за замовчуванням 9016)")
    parser.add_argument("--interval", type=float, default=2.5, help="Інтервал відправки (сек)")
    parser.add_argument(
        "--demo-errors",
        action="store_true",
        help="Надіслати на старті невалідний запис і битий JSON для тестування стійкості",
    )
    args = parser.parse_args()

    run_sensor(args.id, args.host, args.port, args.interval, args.demo_errors)