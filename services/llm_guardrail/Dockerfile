FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY shared_contracts ./shared_contracts
COPY data_access ./data_access
COPY services/__init__.py ./services/__init__.py
COPY services/llm_guardrail ./services/llm_guardrail
ENV PYTHONPATH=/app
EXPOSE 8002
CMD ["uvicorn", "services.llm_guardrail.app:app", "--host", "0.0.0.0", "--port", "8002"]
