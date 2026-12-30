terraform {
  required_version = ">= 1.9.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.100"
    }
  }
  # State stays local and is thrown away with the CI runner: the target is an emulator, not an account.
}
