variable "location" {
  type        = string
  description = "Azure deployment region."
  default     = "North Europe"
}

variable "environment" {
  type        = string
  description = "Deployment environment."
  default     = "dev"

  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "Environment must be dev, staging or prod."
  }
}

variable "aks_node_count" {
  type        = number
  description = "Number of AKS system nodes."
  default     = 2

  validation {
    condition     = var.aks_node_count >= 2 && floor(var.aks_node_count) == var.aks_node_count
    error_message = "At least two system nodes are required."
  }
}

variable "aks_vm_size" {
  type        = string
  description = "AKS node VM size."
  default     = "Standard_D4s_v5"
}

variable "postgresql_sku" {
  type        = string
  description = "PostgreSQL Flexible Server SKU."
  default     = "GP_Standard_D2ds_v5"
}
