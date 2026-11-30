from apps.core.crud import master_urls

from .masters import ApprovalPolicyMaster, BankMaster, SalesPersonMaster, TermsMaster

app_name = "masterdata"

urlpatterns = master_urls(BankMaster, TermsMaster, SalesPersonMaster, ApprovalPolicyMaster, namespace="masterdata")
