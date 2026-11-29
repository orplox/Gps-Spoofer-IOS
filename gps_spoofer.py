import os
import sys
import time
import subprocess
import threading
from datetime import datetime

try:
    import pymobiledevice3
except ImportError:
    print("=" * 65)
    print("        LIBRERÍA 'pymobiledevice3' NO ENCONTRADA")
    print("=" * 65)
    print("\nInstalando automáticamente ahora mismo...")
    try:
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-U", "pymobiledevice3"])
        import pymobiledevice3
        print("[✓] ¡Librería instalada con éxito!")
    except Exception as e:
        print(f"[!] Error al instalar: {e}")
        input("Presiona Enter para salir...")
        sys.exit(1)


class GPSSpoofer:
    def __init__(self):
        self.py_exec = sys.executable
        self.device_name = "iPhone"
        self.current_lat = None
        self.current_lon = None
        self.is_spoofing = False
        self.spoofer_process = None
        self.stop_signal = threading.Event()
        self.worker_thread = None
        self.refresh_interval = 5  # Segundos entre comprobaciones
        self.pulse_count = 0
        self.lock = threading.Lock()

    def clear_screen(self):
        os.system('cls' if os.name == 'nt' else 'clear')

    def run_quick_cmd(self, args, timeout=10):
        """Ejecuta un comando que sí finaliza rápidamente (ej: list, info, clear)"""
        cmd = [self.py_exec, "-m", "pymobiledevice3"] + args
        try:
            res = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=timeout
            )
            return res.returncode == 0, res.stdout, res.stderr
        except Exception as e:
            return False, "", str(e)

    def detect_device(self):
        """Detecta si hay un iPhone conectado por USB usando usbmux"""
        self.clear_screen()
        print("=" * 65)
        print("          BUSCANDO IPHONE CONECTADO POR CABLE USB          ")
        print("=" * 65)
        print("[*] Asegúrate de que el iPhone:")
        print("    1. Esté conectado por cable a la PC.")
        print("    2. Esté desbloqueado.")
        print("    3. Si pide 'Confiar en este ordenador', pulsa CONFIAR.")
        print("-" * 65)

        while True:
            success, stdout, _ = self.run_quick_cmd(["usbmux", "list"])
            if success and stdout.strip() and "[]" not in stdout:
                print("\n[✓] ¡Dispositivo USB detectado!")
                print(stdout.strip())
                
                # Intentar leer el nombre
                info_success, info_out, _ = self.run_quick_cmd(["lockdown", "info"])
                if info_success and info_out:
                    for line in info_out.splitlines():
                        if "DeviceName:" in line:
                            self.device_name = line.split(":", 1)[1].strip()
                            break

                print(f"\n[i] Dispositivo listo: {self.device_name}")
                time.sleep(1.5)
                return True
            else:
                print("[!] Esperando iPhone... Conecta el cable USB...", end="\r")
                time.sleep(2)

    def _start_spoofer_process(self, lat, lon):
        """
        Lanza el proceso de pymobiledevice3 en segundo plano.
        Por diseño, este comando NO termina: se mantiene abierto manteniendo la
        conexión DVT activa para que la ubicación se congele en el iPhone.
        """
        # Detener proceso previo si existe
        self._stop_spoofer_process()

        # Intento 1: Modo moderno (iOS 17 y 18+)
        cmd_ios17 = [
            self.py_exec, "-m", "pymobiledevice3",
            "developer", "dvt", "simulate-location", "set",
            "--", str(lat), str(lon)
        ]
        
        proc = subprocess.Popen(
            cmd_ios17,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True
        )

        # Esperar 2.5 segundos para comprobar si el proceso arrancó bien o falló
        time.sleep(2.5)
        if proc.poll() is None:
            # Sigue corriendo: ¡Conexión DVT establecida exitosamente!
            self.spoofer_process = proc
            return True, "OK"

        # Si falló, capturamos el error
        _, stderr_17 = proc.communicate()

        # Intento 2: Modo clásico (iOS 16 o anterior)
        cmd_legacy = [
            self.py_exec, "-m", "pymobiledevice3",
            "developer", "simulate-location", "set",
            str(lat), str(lon)
        ]

        proc_leg = subprocess.Popen(
            cmd_legacy,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True
        )

        time.sleep(2)
        if proc_leg.poll() is None:
            self.spoofer_process = proc_leg
            return True, "OK"

        _, stderr_leg = proc_leg.communicate()
        error_msg = stderr_17.strip() or stderr_leg.strip() or "No se pudo iniciar el servicio de ubicación."
        return False, error_msg

    def _stop_spoofer_process(self):
        """Mata el proceso activo de spoofing"""
        if self.spoofer_process is not None:
            try:
                self.spoofer_process.terminate()
                self.spoofer_process.wait(timeout=2)
            except Exception:
                try:
                    self.spoofer_process.kill()
                except Exception:
                    pass
            self.spoofer_process = None

    def _clear_location_device(self):
        """Restaura la ubicación real en el iPhone"""
        self._stop_spoofer_process()
        self.run_quick_cmd(["developer", "dvt", "simulate-location", "clear"])
        self.run_quick_cmd(["developer", "simulate-location", "clear"])

    def _watchdog_loop(self):
        """
        Comprueba cada 5 segundos que la conexión siga viva y el GPS congelado.
        Si la conexión se cerrara inesperadamente, la reinicia de inmediato.
        """
        while not self.stop_signal.is_set():
            with self.lock:
                active = self.is_spoofing
                lat = self.current_lat
                lon = self.current_lon

            if active and lat is not None and lon is not None:
                # Comprobar si el proceso de simulación sigue vivo
                if self.spoofer_process is None or self.spoofer_process.poll() is not None:
                    # Se cerró: reiniciarlo automáticamente
                    self._start_spoofer_process(lat, lon)
                
                with self.lock:
                    self.pulse_count += 1

            # Pausa de 5 segundos comprobando frecuentemente si se pide salir
            for _ in range(self.refresh_interval * 2):
                if self.stop_signal.is_set():
                    break
                time.sleep(0.5)

    def start_worker(self):
        self.stop_signal.clear()
        self.worker_thread = threading.Thread(target=self._watchdog_loop, daemon=True)
        self.worker_thread.start()

    def live_monitor(self):
        """Pantalla de monitoreo en tiempo real"""
        self.clear_screen()
        print("=" * 65)
        print("          SPOOFER ACTIVO - GPS CONGELADO Y BLOQUEADO       ")
        print("=" * 65)
        print(f" Dispositivo:         {self.device_name}")
        print(f" Coordenadas fijas:   Lat {self.current_lat}, Lon {self.current_lon}")
        print(f" Estado:              Conexión DVT activa (GPS real 100% anulado)")
        print(f" Verificación:        Cada {self.refresh_interval} segundos")
        print("-" * 65)
        print(" Presiona [ Ctrl + C ] para regresar al menú principal.")
        print("-" * 65)

        last_pulse = -1
        try:
            while self.is_spoofing:
                if self.pulse_count != last_pulse:
                    last_pulse = self.pulse_count
                    now = datetime.now().strftime("%H:%M:%S")
                    print(f" [{now}] [Pulso #{last_pulse:04d}] Enlace USB activo. Coordenadas fijas en el iPhone.")
                time.sleep(0.5)
        except KeyboardInterrupt:
            print("\n\n[*] Volviendo al menú principal (el spoofing sigue activo en segundo plano)...")
            time.sleep(1.5)

    def main_menu(self):
        self.detect_device()
        self.start_worker()

        while True:
            self.clear_screen()
            print("=================================================================")
            print("         SIMULADOR GPS CONTINUO PARA IPHONE               ")
            print("=================================================================")
            with self.lock:
                if self.is_spoofing:
                    status = f"ACTIVO -> Lat: {self.current_lat}, Lon: {self.current_lon} (Pulsos: {self.pulse_count})"
                else:
                    status = "INACTIVO (GPS Real del iPhone)"

            print(f" Dispositivo: {self.device_name}")
            print(f" Estado:      {status}")
            print(f" Intervalo:   Cada {self.refresh_interval} segundos")
            print("-" * 65)
            print(" 1. Fijar coordenadas y congelar ubicación")
            print(" 2. Ver pantalla de monitoreo en vivo")
            print(" 3. Restaurar ubicación física real (Detener Spoofer)")
            print(" 4. Salir")
            print("-" * 65)

            opcion = input("Selecciona una opción (1-4): ").strip()

            if opcion == "1":
                try:
                    lat_str = input("\nIntroduce la Latitud (ej. 40.7128): ").strip()
                    lon_str = input("Introduce la Longitud (ej. -74.0060): ").strip()
                    lat = float(lat_str)
                    lon = float(lon_str)

                    if not (-90.0 <= lat <= 90.0) or not (-180.0 <= lon <= 180.0):
                        print("[!] Error: Coordenadas fuera de rango válido.")
                        input("Presiona Enter para continuar...")
                        continue

                    print("\n[*] Estableciendo enlace continuo con el iPhone...")
                    ok, msg = self._start_spoofer_process(lat, lon)
                    if ok:
                        with self.lock:
                            self.current_lat = lat
                            self.current_lon = lon
                            self.is_spoofing = True
                            self.pulse_count = 1
                        print("[✓] ¡Ubicación bloqueada y fijada con éxito!")
                        time.sleep(1)
                        self.live_monitor()
                    else:
                        print(f"\n[!] Error al conectar con el servicio: {msg}")
                        print("\nConsejo:")
                        print("1. En iOS 16+, asegúrate de activar 'Modo Desarrollador' en Ajustes.")
                        print("2. Desbloquea la pantalla del iPhone.")
                        input("\nPresiona Enter para continuar...")

                except ValueError:
                    print("[!] Error: Debes ingresar números decimales válidos.")
                    input("Presiona Enter para continuar...")

            elif opcion == "2":
                if not self.is_spoofing:
                    print("\n[!] El spoofer no está activo. Usa la opción 1 primero.")
                    input("Presiona Enter para continuar...")
                else:
                    self.live_monitor()

            elif opcion == "3":
                print("\n[*] Restaurando GPS físico...")
                with self.lock:
                    self.is_spoofing = False
                    self.current_lat = None
                    self.current_lon = None
                self._clear_location_device()
                print("[✓] Ubicación física real restaurada.")
                input("\nPresiona Enter para continuar...")

            elif opcion == "4":
                print("\n[*] ¿Deseas restaurar la ubicación real antes de salir? (s/n): ", end="")
                resp = input().strip().lower()
                if resp in ["s", "si", "y", "yes"]:
                    self._clear_location_device()
                else:
                    self._stop_spoofer_process()
                
                self.stop_signal.set()
                print("[*] Programa finalizado. ¡Hasta luego!")
                break
            else:
                print("[!] Opción inválida.")
                time.sleep(1)


if __name__ == "__main__":
    app = GPSSpoofer()
    try:
        app.main_menu()
    except KeyboardInterrupt:
        print("\n\n[*] Programa interrumpido.")
        sys.exit(0)
