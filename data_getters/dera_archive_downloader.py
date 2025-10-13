# Databricks notebook source
# Uses sp_az_dp_databricks_dev credentials
# bar
configs = {"fs.azure.account.auth.type": "OAuth",
       "fs.azure.account.oauth.provider.type": "org.apache.hadoop.fs.azurebfs.oauth2.ClientCredsTokenProvider",
       "fs.azure.account.oauth2.client.id": "5077e40e-2da8-4bc1-b30c-e8fb87a36d51",
       "fs.azure.account.oauth2.client.secret": "xx",
       "fs.azure.account.oauth2.client.endpoint": "https://login.microsoftonline.com/3ce6b0b4-da74-41c3-8955-a44959b72ad7/oauth2/token",
       "fs.azure.createRemoteFileSystemDuringInitialization": "true"}


# COMMAND ----------

# # Mounting the storage is done only once for workspace. 
# dbutils.fs.mount(
# source = "abfss://stockdata@tietovarasto.dfs.core.windows.net/",
# mount_point = "/mnt/stock_analysis/",
# extra_configs = configs)

# # Unmounting / remounting is needed f.ex when you change credential or SP secret.
# dbutils.fs.unmount("/mnt/stock_analysis/")

# COMMAND ----------

# MAGIC %pip install beautifulsoup4

# COMMAND ----------

import requests
from bs4 import BeautifulSoup
from multiprocessing.pool import ThreadPool
from glob import glob
from os import path
from zipfile import ZipFile

# COMMAND ----------

dbutils.fs.ls('/mnt/stock_analysis/dera')

# COMMAND ----------

base_url = 'https://www.sec.gov'
destination_path = '/mnt/stock_analysis/dera'

# COMMAND ----------

## Parse list of download urls from dera website
html_doc = requests.get('https://www.sec.gov/dera/data/financial-statement-data-sets.html')
soup = BeautifulSoup(html_doc.text, 'html.parser')

def has_download_attribute(tag):
    return tag.has_attr('download')

zipList = soup.find_all(has_download_attribute)
## Checks if the list is populated. Sometimes source throtles the queries and returns "Request Rate Threshold Exceeded"
assert len(zipList)>0
all_urls = [base_url + download_link.attrs['href'] for download_link in zipList]

# COMMAND ----------

## Check what files have already been downloaded in order to download only new files
## Filter previously downloaded files from parser download url list
downloaded_files = [path.basename(file) for file in glob(destination_path+"zips/"+"*.zip")] 
download_urls_for_new_files = [url for url in all_urls if all(downloaded_file not in url for downloaded_file in downloaded_files)]

# COMMAND ----------

def download_file_from_url(url):
  print("downloading: ",url)
  file_name_start_pos = url.rfind("/") + 1
  file_name = url[file_name_start_pos:]
 
  response = requests.get(url, stream=True)
  if response.status_code == requests.codes.ok:
    with open(destination_path+"zips/"+file_name, 'wb') as newFile:
      for data in response:
        newFile.write(data)
  return 'File downloaded: '+url


# COMMAND ----------

results = ThreadPool(5).imap_unordered(download_file_from_url, download_urls_for_new_files)
for r in results:
    print(r)

# COMMAND ----------

dera_zip_files = glob(destination_path+"zips/"+"*.zip")

# COMMAND ----------

def unzip_dera_file_contents_to_subdirs(zip_file_path):
    period = path.basename(zip_file_path)[:6]
    with ZipFile(zip_file_path,'r') as file:
        for zipInfo in file.infolist():
            zipInfo.filename = period +"-"+ zipInfo.orig_filename
            file.extract(zipInfo, path = destination_path + zipInfo.orig_filename[:zipInfo.orig_filename.rfind(".")])
    file.close()


# COMMAND ----------

## Unzips only files containing "202"
dera_zip_files = filter(lambda file: '202' in file, dera_zip_files)

# COMMAND ----------

for file in dera_zip_files:
    unzip_dera_file_contents_to_subdirs(file)

# COMMAND ----------

# MAGIC %md
# MAGIC - SUB (Submissions)
# MAGIC - TAG (Tags)
# MAGIC - NUM (Numbers)
# MAGIC - PRE (Presentation of Statements)

# COMMAND ----------

dera_submissions = spark.read.format('csv').options(header=True, inferSchema=True, delimiter='\t').load(f'{destination_path}/sub/')
dera_submissions.write.mode("overwrite").saveAsTable('dera.submissions')

# COMMAND ----------

dera_numbers = spark.read.format('csv').options(header=True, inferSchema=True, delimiter='\t').load(f'{destination_path}/num/')
dera_numbers.write.mode("overwrite").saveAsTable('dera.numbers')

# COMMAND ----------

dera_tags = spark.read.format('csv').options(header=True, inferSchema=True, delimiter='\t').load(f'{destination_path}/tag/')
dera_tags.write.mode("overwrite").saveAsTable('dera.tag')

# COMMAND ----------

dera_presentation = spark.read.format('csv').options(header=True, inferSchema=True, delimiter='\t').load(f'{destination_path}/pre/')
dera_presentation.write.mode("overwrite").saveAsTable('dera.presentation')

# COMMAND ----------

# MAGIC %md
# MAGIC * https://www.sec.gov/files/company_tickers_mf.json
# MAGIC * https://www.sec.gov/files/company_tickers.json
# MAGIC * https://www.sec.gov/files/company_tickers_exchange.json
# MAGIC
# MAGIC As of 2021 onwards, the SEC provides the following methods for obtaining CIK, ticker, and exchanges:
# MAGIC
# MAGIC Ticker, CIK, EDGAR conformed company name associations: https://www.sec.gov/files/company_tickers.json
# MAGIC EDGAR conformed company name, CIK, ticker, exchange associations: https://www.sec.gov/files/company_tickers_exchange.json
# MAGIC Mutual fund CIK, series ID, class ID, ticker: https://www.sec.gov/files/company_tickers_mf.json
# MAGIC
# MAGIC Historical prices:
# MAGIC https://stooq.com/db/h/
# MAGIC
# MAGIC #Manual
# MAGIC https://www.sec.gov/files/aqfs.pdf
