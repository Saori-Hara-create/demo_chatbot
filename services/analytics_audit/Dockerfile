FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY shared_contracts ./shared_contracts
COPY data_access ./data_access
COPY services/__init__.py ./services/__init__.py
COPY services/analytics_audit ./services/analytics_audit
ENV PYTHONPATH=/app
EXPOSE 8005
CMD ["uvicorn", "services.analytics_audit.app:app", "--host", "0.0.0.0", "--port", "8005"]
