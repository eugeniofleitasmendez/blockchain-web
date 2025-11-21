import subprocess
import webbrowser
import time
import os
import sys
import signal

# Configuración de nodos
nodos = [
    {'carpeta': 'node5000', 'puerto': 5000},
    {'carpeta': 'node5001', 'puerto': 5001},
    {'carpeta': 'node5002', 'puerto': 5002},
]

# Guardar procesos para poder cerrar después
procesos = []

try:
    for nodo in nodos:
        carpeta = nodo['carpeta']
        puerto = nodo['puerto']

        # Abrir el nodo en su carpeta
        print(f"Iniciando {carpeta} en puerto {puerto}...")
        proceso = subprocess.Popen(
            [sys.executable, 'app.py', str(puerto)],
            cwd=carpeta
        )
        procesos.append(proceso)

        # Esperamos un poquito antes de abrir el navegador
        time.sleep(1)

        # Abrir navegador
        url = f'http://127.0.0.1:{puerto}/'
        webbrowser.open(url)

    print("Todos los nodos iniciados. Presiona Ctrl+C para cerrar.")
    # Mantener el script corriendo
    while True:
        time.sleep(1)

except KeyboardInterrupt:
    print("\nDeteniendo todos los nodos...")
    for p in procesos:
        # Enviar señal de interrupción para cerrar los nodos
        if os.name == 'nt':
            p.send_signal(signal.CTRL_BREAK_EVENT)
        else:
            p.terminate()
    print("Todos los nodos detenidos.")
