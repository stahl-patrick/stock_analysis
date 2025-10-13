# Databricks notebook source
# MAGIC %md
# MAGIC https://www.sec.gov/files/company_tickers_exchange.json
# MAGIC

# COMMAND ----------

import requests

# COMMAND ----------

company_ticker_and_exchange_response = requests.get('https://www.sec.gov/files/company_tickers_exchange.json')

# COMMAND ----------

company_ticker_and_exchange = spark.createDataFrame(data=company_tickers_exchange_response.json()["data"], 
                          schema= company_tickers_exchange_response.json()["fields"])

# COMMAND ----------

# MAGIC %sql
# MAGIC create database if not exists stock_analysis

# COMMAND ----------

company_ticker_and_exchange.write.mode("overwrite").saveAsTable("stock_analysis.company_ticker_and_exchange")

# COMMAND ----------

# %sql
# select * from stock_analysis.company_ticker_and_exchange
# limit 10
