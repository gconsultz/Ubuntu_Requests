import requests
import os
from urllib.parse import urlparse

def main():
    print("Welcome to the Ubuntu Image Fetcher (multi-URL)")
    print("A tool for mindfully collecting images from the web\n")

    # Get input (URLs or @file)
    urls_input = input("Enter image URLs (comma-separated) or '@urls.txt' to load from a file:\n> ").strip()

    urls = []
    if urls_input.startswith("@"):
        filename = urls_input[1:]
        try:
            with open(filename, "r") as f:
                urls = [line.strip() for line in f if line.strip()]
        except Exception as e:
            print(f"✗ Could not read file {filename}: {e}")
    else:
        urls = [u.strip() for u in urls_input.split(",") if u.strip()]

    if not urls:
        print("No URLs provided. Exiting.")
        return

    # Create directory if it doesn't exist
    os.makedirs("Fetched_Images", exist_ok=True)

    for url in urls:
        try:
            # Fetch the image
            response = requests.get(url, timeout=10)
            response.raise_for_status()

            # Extract filename and clean it
            parsed_url = urlparse(url)
            filename = os.path.basename(parsed_url.path).split("?")[0]
            if not filename:
                filename = "downloaded_image.jpg"
            if not filename.endswith((".jpg", ".jpeg", ".png")):
                filename += ".jpg"

            # Path where image will be saved
            filepath = os.path.join("Fetched_Images", filename)

            # Duplicate check
            if os.path.exists(filepath):
                print(f"⚠ Skipped duplicate: {filename} already exists.")
                continue

            # Save the image
            with open(filepath, 'wb') as f:
                f.write(response.content)

            print(f"✓ Successfully fetched: {filename}")
            print(f"✓ Image saved to {filepath}")

        except requests.exceptions.RequestException as e:
            print(f"✗ Connection error for {url}: {e}")
        except Exception as e:
            print(f"✗ An error occurred for {url}: {e}")

    print("\nConnection strengthened. Community enriched.")

if __name__ == "__main__":
    main()
