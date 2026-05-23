FROM python:3.12-slim

WORKDIR /app

# Install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt fastmcp

# Copy scripts and data
COPY scripts/ ./scripts/
COPY data/source/ ./data/source/
COPY data/transformed/ ./data/transformed/
COPY shapes/ ./shapes/
COPY profiles/ ./profiles/

# Default: run MCP server
CMD ["python", "scripts/mcp_server.py"]
