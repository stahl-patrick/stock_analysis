# Databricks notebook source
# MAGIC %sh
# MAGIC ls /dbfs/mnt/dera/sub

# COMMAND ----------

# MAGIC %sql
# MAGIC select * from stock_analysis.company_ticker_and_exchange
# MAGIC where name like '%NVIDIA%'
# MAGIC limit 10

# COMMAND ----------

dera_submissions = spark.read.table('dera.submissions')

# COMMAND ----------

display(dera_submissions.filter(dera_submissions["cik"] == "1045810"))

# COMMAND ----------

dera_submissions.filter(dera_submissions["form"] == "10-K").count()

# COMMAND ----------

dera_numbers = spark.read.format('csv').options(header=True, inferSchema=True, delimiter= "\t").load('/mnt/dera/num/2019q3-num.txt')

# COMMAND ----------

display(dera_numbers.filter(dera_numbers["adsh"] == '0001564590-19-028491').filter(dera_numbers["tag"]== "Revenues"))

# COMMAND ----------

dera_numbers.select("tag").filter(dera_numbers.tag == "Turnover").head(5)

# COMMAND ----------


