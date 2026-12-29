FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY monitoring.py ssh_setup.py extras.py core.py bot.py ./
CMD ["python","-B","bot.py"]
