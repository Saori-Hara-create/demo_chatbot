FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY shared_contracts ./shared_contracts
COPY data_access ./data_access
COPY services/__init__.py ./services/__init__.py
COPY services/rag_engine ./services/rag_engine
ENV PYTHONPATH=/app
EXPOSE 8001
CMD ["uvicorn", "services.rag_engine.app:app", "--host", "0.0.0.0", "--port", "8001"]
