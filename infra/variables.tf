variable "region" {
  description = "Region name used by the lab (emulated)"
  type        = string
  default     = "ap-south-1"
}

variable "emulator_endpoint" {
  description = "Endpoint of the AWS emulator"
  type        = string
  default     = "http://localhost:4566"

  validation {
    condition     = !strcontains(var.emulator_endpoint, "amazonaws.com")
    error_message = "This configuration is for an emulator only; do not point it at real AWS."
  }
}

variable "name_prefix" {
  description = "Prefix of every resource name; matches triage_lab/config.py"
  type        = string
  default     = "triage-lab"
}

variable "log_group" {
  description = "CloudWatch log group of the API request logs"
  type        = string
  default     = "/triage-lab/api"
}

variable "log_retention_days" {
  type    = number
  default = 30
}
