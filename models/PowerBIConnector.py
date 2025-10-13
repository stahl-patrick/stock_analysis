# Databricks notebook source
# MAGIC %sh
# MAGIC ls /dbfs/mnt/dera/

# COMMAND ----------

dera_numbers = spark.read.format('csv').options(header=True, inferSchema=True, delimiter= "\t").load('/mnt/dera/num/*-num.txt')

# COMMAND ----------

dera_submissions = spark.read.format('csv').options(header=True, inferSchema=True, delimiter= "\t").load('/mnt/dera/sub/*.txt')

# COMMAND ----------

dera_numbers.createOrReplaceTempView("dera_numbers")
dera_submissions.createOrReplaceTempView("dera_submissions")


# COMMAND ----------

dera_submissions.write.mode("overwrite").saveAsTable("dera_submissions")

# COMMAND ----------

dera_numbers.write.mode("overwrite").saveAsTable("dera_numbers")

# COMMAND ----------

dera_numbers.count()
