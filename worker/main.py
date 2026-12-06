import time

def main():
    print("Worker started successfully!", flush=True)

    while True:
        print("Worker is running...", flush=True)
        time.sleep(30)


if __name__ == "__main__":
    main()