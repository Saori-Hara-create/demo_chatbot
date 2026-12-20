FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY shared_contracts ./shared_contracts
COPY data_access ./data_access
COPY services/__init__.py ./services/__init__.py
COPY services/handover_service ./services/handover_service
ENV PYTHONPATH=/app
EXPOSE 8003
CMD ["uvicorn", "services.handover_service.app:app", "--host", "0.0.0.0", "--port", "8003"]
