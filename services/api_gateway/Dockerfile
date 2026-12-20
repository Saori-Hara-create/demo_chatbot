FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY shared_contracts ./shared_contracts
COPY data_access ./data_access
COPY services/__init__.py ./services/__init__.py
COPY services/api_gateway ./services/api_gateway
COPY web ./web
ENV PYTHONPATH=/app
EXPOSE 8000
CMD ["uvicorn", "services.api_gateway.app:app", "--host", "0.0.0.0", "--port", "8000"]
