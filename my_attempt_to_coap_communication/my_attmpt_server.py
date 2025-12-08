import socket

sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock.bind(('0.0.0.0', 5688))
sock.settimeout(1)  # 1 second timeout
print("Listening for UDP packets on 0.0.0.0:5688")
try:
    while True:
        try:
            data, addr = sock.recvfrom(1024)
            print(f"Received from {addr}: {data}")
        except socket.timeout:
            continue
except KeyboardInterrupt:
    print("\nServer stopped by user (Ctrl+C).")
    sock.close()