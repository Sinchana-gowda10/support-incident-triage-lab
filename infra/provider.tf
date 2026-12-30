# The provider only ever talks to an AWS emulator (LocalStack). Dummy keys, no real account.
provider "aws" {
  region                      = var.region
  access_key                  = "test"
  secret_key                  = "test"
  s3_use_path_style           = true
  skip_credentials_validation = true
  skip_metadata_api_check     = true
  skip_requesting_account_id  = true

  endpoints {
    cloudwatch = var.emulator_endpoint
    dynamodb   = var.emulator_endpoint
    logs       = var.emulator_endpoint
    s3         = var.emulator_endpoint
    sts        = var.emulator_endpoint
  }

  default_tags {
    tags = {
      project     = "support-incident-triage-lab"
      environment = "emulated"
      managed-by  = "terraform"
    }
  }
}
