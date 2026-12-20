FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY shared_contracts ./shared_contracts
COPY data_access ./data_access
COPY services/__init__.py ./services/__init__.py
COPY services/knowledge_cms ./services/knowledge_cms
ENV PYTHONPATH=/app
EXPOSE 8004
CMD ["uvicorn", "services.knowledge_cms.app:app", "--host", "0.0.0.0", "--port", "8004"]
