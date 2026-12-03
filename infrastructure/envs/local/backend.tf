terraform {
  backend "s3" {
    bucket = "rag-tfstate-local"
    key    = "infrastructure/local.tfstate"
    region = "eu-central-1"
    endpoints = {
      s3 = "http://localhost:4566"
    }
    use_path_style              = true
    skip_credentials_validation = true
    skip_region_validation      = true
    skip_metadata_api_check     = true
    skip_requesting_account_id  = true
    use_lockfile                = true
  }
}
