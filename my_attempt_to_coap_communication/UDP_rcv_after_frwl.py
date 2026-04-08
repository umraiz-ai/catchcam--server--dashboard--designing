# UDP_rcv_after_frwl.py (replace file contents)
import socket
import time
import os

BUFFER_SIZE = 1024
LISTEN_PORT = 5688
# Replace this with your server IP (the one Wireshark showed): 192.168.112.81
LISTEN_IP = "0.0.0.0"

sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)

try:
    sock.bind((LISTEN_IP, LISTEN_PORT))
    sock.settimeout(1)  # 1 second timeout for interruptibility
    print(f"PID={os.getpid()} Bound UDP socket to {LISTEN_IP}:{LISTEN_PORT}")
    print("Starting receive loop (press Ctrl+C to stop)...")
    while True:
        try:
            data, addr = sock.recvfrom(BUFFER_SIZE)
            print(time.strftime("%H:%M:%S"), f"Received from {addr}: {data!r}")
        except socket.timeout:
            # heartbeat so you can see the process is alive
            # remove this line later if noisy
            print(time.strftime("%H:%M:%S"), "tick")
            continue
except KeyboardInterrupt:
    print("\nServer stopped by user (Ctrl+C).")
except socket.error as e:
    print(f"Socket error: {e}")
finally:
    sock.close()
    print("Socket closed.")