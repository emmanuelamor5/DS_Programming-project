FROM python:3.10-slim

WORKDIR /app

# Copy the server script
COPY server.py .

# Expose the server port
EXPOSE 5000

# Run the server
CMD ["python", "server.py"]
