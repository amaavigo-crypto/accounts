
import { useEffect, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import {
  getDashboard,
  getBills,
  getVendors,
  getBillDetails,
  createBill,
  updateBill,
  cancelBill,
  recordPayment,
  createVendor,
  updateVendor,
  getInvoices,
  uploadInvoice,
  extractInvoiceText,
  getInvoiceText,
  extractInvoiceAI,
  getInvoiceAIData,
  matchInvoiceVendor,
  getInvoiceVendorMatch,
  getInvoiceReview,
  saveInvoiceReview,
  approveInvoice,
  getClients,
  createClient,
  updateClient,
  uploadClientDocument,
  updateClientStage,
  updateClientDocumentStatus,
  approveClientCredit,
  approveClientFinance,
  saveClientTallyMapping,
  getProformas,
  createProforma,
  updateProformaStatus,
  getProformaPdfUrl,
  getInvoiceFileUrl,
  getARInvoices,
  getARInvoice,
  getARReminders,
  updateARReminder,
  approveARReminder,
  rejectARReminder,
  sendARReminder,
} from "./services/api";
import "./App.css";
import { FinanceNav } from "./finance/FinanceApp";

const initialBillForm = {
  vendor_id: "",
  bill_number: "",
  bill_date: new Date().toISOString().slice(0, 10),
  due_date: "",
  description: "",
  subtotal: "",
  tax_amount: "0",
};

const initialPaymentForm = {
  amount: "",
  payment_date: new Date().toISOString().slice(0, 10),
  payment_method: "BANK TRANSFER",
  reference: "",
};

const initialVendorForm = {
  name: "",
  email: "",
  phone: "",
  gstin: "",
};

function App() {
  const location = useLocation();
  const navigate = useNavigate();
  const pagePaths = {
    payables: "/payables",
    vendors: "/vendor-management",
    clients: "/client-management",
    proformas: "/proforma-invoices",
    receivables: "/accounts-receivable",
  };
  const pathPages = Object.fromEntries(
    Object.entries(pagePaths).map(([page, path]) => [path, page])
  );
  const activePage = pathPages[location.pathname] || "payables";

  const [dashboard, setDashboard] = useState({});
  const [bills, setBills] = useState([]);
  const [vendors, setVendors] = useState([]);
  const [clients, setClients] = useState([]);
  const [proformas, setProformas] = useState([]);
  const [arInvoices, setArInvoices] = useState([]);
  const [arReminders, setArReminders] = useState([]);
  const [arSearch, setArSearch] = useState("");
  const [arStatusFilter, setArStatusFilter] = useState("ALL");
  const [selectedARInvoice, setSelectedARInvoice] = useState(null);
  const [showProformaForm, setShowProformaForm] = useState(false);
  const [proformaForm, setProformaForm] = useState({ client_id: "", issue_date: new Date().toISOString().slice(0, 10), valid_until: "", currency: "INR", reference: "", payment_terms: "", notes: "", lines: [{ description: "", quantity: "1", unit_price: "0", discount_amount: "0", tax_rate: "0" }] });
  const [showClientForm, setShowClientForm] = useState(false);
  const [clientForm, setClientForm] = useState({ client_code: "", legal_name: "", trade_name: "", country: "India", billing_email: "", billing_phone: "", accounts_email: "", gstin: "", pan: "", billing_address: "", service_address: "", currency: "INR", invoice_frequency: "Monthly", payment_terms_days: 30 });
  const [editingClientId, setEditingClientId] = useState(null);
  const [expandedClientId, setExpandedClientId] = useState(null);
  const [clientDocument, setClientDocument] = useState(null);
  const [invoices, setInvoices] = useState([]);
  const [invoiceFile, setInvoiceFile] = useState(null);
  const [invoiceReview, setInvoiceReview] = useState(null);
  const [reviewForm, setReviewForm] = useState({});
  const [reviewVendorId, setReviewVendorId] = useState("");
  const [reviewLoading, setReviewLoading] = useState(false);
  const [reviewInvoiceId, setReviewInvoiceId] = useState(null);

  const [processingInvoiceId, setProcessingInvoiceId] = useState(null);
  const [processingAIInvoiceId, setProcessingAIInvoiceId] = useState(null);
  const [matchingInvoiceId, setMatchingInvoiceId] = useState(null);

  const [selectedInvoiceText, setSelectedInvoiceText] = useState(null);
  const [selectedAIInvoice, setSelectedAIInvoice] = useState(null);
  const [selectedVendorMatch, setSelectedVendorMatch] = useState(null);

  const [searchTerm, setSearchTerm] = useState("");
  const [statusFilter, setStatusFilter] = useState("ALL");

  const [showBillForm, setShowBillForm] = useState(false);
  const [showVendorForm, setShowVendorForm] = useState(false);

  const [editingBill, setEditingBill] = useState(null);
  const [editingVendor, setEditingVendor] = useState(null);

  const [selectedBill, setSelectedBill] = useState(null);
  const [billDetails, setBillDetails] = useState(null);
  const [detailsLoading, setDetailsLoading] = useState(false);

  const [billForm, setBillForm] = useState(initialBillForm);
  const [paymentForm, setPaymentForm] = useState(initialPaymentForm);
  const [vendorForm, setVendorForm] = useState(initialVendorForm);

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");

  async function loadData() {
    try {
      const [
        dashboardData,
        billsData,
        vendorsData,
        invoicesData,
        clientsData,
        proformasData,
      ] = await Promise.all([
        getDashboard(),
        getBills(),
        getVendors(),
        getInvoices(),
        getClients(),
        getProformas(),
      ]);

      setDashboard(dashboardData);
      setBills(billsData);
      setVendors(vendorsData);
      setInvoices(invoicesData);
      setClients(clientsData);
      setProformas(proformasData);
      setError("");
    } catch (err) {
      setError("Could not load data. Check whether the backend is running.");
    }
  }

  useEffect(() => {
    loadData();
    loadARData();
  }, []);

  async function loadARData() {
    try {
      const [data, reminders] = await Promise.all([getARInvoices(), getARReminders()]);
      setArInvoices(data);
      setArReminders(reminders);
    } catch (err) {
      setError(err.message || "Could not load receivables.");
    }
  }

  async function refreshARReminders() {
    const reminders = await getARReminders();
    setArReminders(reminders);
  }

  async function handleEditARReminder(reminder) {
    const recipient_email = window.prompt("Recipient email:", reminder.recipient_email || "");
    if (recipient_email === null) return;
    const subject = window.prompt("Email subject:", reminder.subject || "");
    if (subject === null) return;
    const message = window.prompt("Email message:", reminder.message || "");
    if (message === null) return;
    try {
      await updateARReminder(reminder.id, { recipient_email, subject, message });
      await refreshARReminders();
      setSuccess("Reminder draft updated.");
      setError("");
    } catch (err) { setError(err.message || "Could not update reminder."); }
  }

  async function handleApproveARReminder(reminder) {
    if (!window.confirm("Approve this reminder? It will NOT be emailed until you separately choose Send.")) return;
    try {
      await approveARReminder(reminder.id);
      await refreshARReminders();
      setSuccess("Reminder approved. It has not been sent.");
      setError("");
    } catch (err) { setError(err.message || "Could not approve reminder."); }
  }

  async function handleRejectARReminder(reminder) {
    const reason = window.prompt("Enter rejection reason:");
    if (!reason || !reason.trim()) return;
    try {
      await rejectARReminder(reminder.id, reason);
      await refreshARReminders();
      setSuccess("Reminder rejected.");
      setError("");
    } catch (err) { setError(err.message || "Could not reject reminder."); }
  }

  async function handleSendARReminder(reminder) {
    if (!window.confirm(`Send this approved reminder to ${reminder.recipient_email}?`)) return;
    try {
      await sendARReminder(reminder.id);
      await refreshARReminders();
      setSuccess("Reminder email sent successfully.");
      setError("");
    } catch (err) { setError(err.message || "Could not send reminder email."); }
  }

  async function openARInvoice(invoice) {
    setSelectedARInvoice(null);
    setDetailsLoading(true);
    setError("");
    try {
      const data = await getARInvoice(invoice.id);
      setSelectedARInvoice(data);
    } catch (err) {
      setError(err.message || "Could not load receivable invoice details.");
    } finally {
      setDetailsLoading(false);
    }
  }

  useEffect(() => {
    if (!pathPages[location.pathname]) {
      navigate("/payables", { replace: true });
    }
  }, [location.pathname, navigate]);

  // Refresh invoice status while the automatic background pipeline is running.
  useEffect(() => {
    const isProcessing = invoices.some((invoice) =>
      ["QUEUED", "PROCESSING"].includes(
        String(invoice.automation_status || "").toUpperCase()
      )
    );
    if (!isProcessing) return;

    const timer = setInterval(async () => {
      try {
        const updatedInvoices = await getInvoices();
        setInvoices(updatedInvoices);
      } catch {
        // Keep the current list; the next poll will retry.
      }
    }, 3000);

    return () => clearInterval(timer);
  }, [invoices]);

  useEffect(() => {
    if (!success) return;

    const timer = setTimeout(() => {
      setSuccess("");
    }, 3000);

    return () => clearTimeout(timer);
  }, [success]);

  function navigateTo(page) {
    const targetPath = pagePaths[page];
    if (!targetPath) return;
    navigate(targetPath);
    setError("");
    setSuccess("");

    setShowBillForm(false);
    setShowVendorForm(false);

    setEditingBill(null);
    setEditingVendor(null);

    setSelectedBill(null);
    setBillDetails(null);
    setSelectedARInvoice(null);
    setInvoiceFile(null);
    setSelectedInvoiceText(null);
    setSelectedAIInvoice(null);
    setSelectedVendorMatch(null);
  }

  async function handleInvoiceFileChange(e) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;

    if (!file.name.toLowerCase().endsWith(".pdf")) {
      setError("Please select a PDF invoice.");
      return;
    }

    setLoading(true);
    setError("");
    setSuccess("");

    try {
      await uploadInvoice(file);
      const updatedInvoices = await getInvoices();
      setInvoices(updatedInvoices);
      setSuccess("Invoice uploaded. Automatic processing has started.");
    } catch (err) {
      setError(err.message || "Could not upload invoice.");
    } finally {
      setLoading(false);
    }
  }

  function openInvoiceReview(invoice) {
    setReviewInvoiceId(invoice.id);
    setInvoiceReview(null);
    setReviewForm({});
    setReviewVendorId("");
    setReviewLoading(true);
    setError("");
    setSuccess("");

    getInvoiceReview(invoice.id)
      .then((result) => {
        const data =
          result.reviewed_data ||
          result.ai_extracted_data ||
          {};
        setInvoiceReview({ ...result, id: invoice.id });
        setReviewForm({
          ...data,
          invoice_number: data.invoice_number ?? "",
          invoice_date: data.invoice_date ?? "",
          due_date: data.due_date ?? "",
          currency: data.currency || "INR",
          taxable_amount: data.taxable_amount ?? "",
          total_tax: data.total_tax ?? "",
          grand_total: data.grand_total ?? "",
          description: data.description ?? "",
        });
        setReviewVendorId(
          String(result.vendor_id || result.matched_vendor?.id || invoice.matched_vendor_id || "")
        );
      })
      .catch((err) => {
        setError(err.message || "Could not load invoice for review.");
        setReviewInvoiceId(null);
      })
      .finally(() => setReviewLoading(false));
  }

  function updateReviewField(e) {
    setReviewForm((current) => ({
      ...current,
      [e.target.name]: e.target.value,
    }));
  }

  async function handleSaveInvoiceReview(e) {
    e.preventDefault();
    if (!reviewInvoiceId) return;

    if (!reviewVendorId) {
      setError("Select a vendor before saving the invoice review.");
      return;
    }

    setReviewLoading(true);
    setError("");
    setSuccess("");
    try {
      const payload = {
        reviewed_data: {
          ...(invoiceReview?.ai_extracted_data || {}),
          ...reviewForm,
        },
        vendor_id: Number(reviewVendorId),
        reviewed_by: "Accountant",
      };
      const result = await saveInvoiceReview(reviewInvoiceId, payload);
      setInvoiceReview((current) => ({
        ...(current || {}),
        ...result,
        review_status: result.review_status || "READY_FOR_APPROVAL",
        reviewed_data: payload.reviewed_data,
      }));
      setSuccess("Invoice review saved. You can now approve it.");
      const updatedInvoices = await getInvoices();
      setInvoices(updatedInvoices);
    } catch (err) {
      setError(err.message || "Could not save invoice review.");
    } finally {
      setReviewLoading(false);
    }
  }

  async function handleApproveInvoice() {
    if (!reviewInvoiceId) return;
    const confirmed = window.confirm(
      "Approve this invoice and create its Vendor Bill in Accounts Payable?"
    );
    if (!confirmed) return;

    setReviewLoading(true);
    setError("");
    setSuccess("");
    try {
      await approveInvoice(reviewInvoiceId, { approved_by: "Accountant" });
      setReviewInvoiceId(null);
      setInvoiceReview(null);
      setReviewForm({});
      setSuccess("Invoice approved. Vendor Bill created in Accounts Payable.");
      await loadData();
    } catch (err) {
      setError(err.message || "Could not approve invoice.");
    } finally {
      setReviewLoading(false);
    }
  }

  async function handleUploadInvoice(e) {
    e.preventDefault();

    if (!invoiceFile) {
      setError("Please select a PDF invoice to upload.");
      return;
    }

    setLoading(true);
    setError("");
    setSuccess("");

    try {
      await uploadInvoice(invoiceFile);
      setInvoiceFile(null);
      setSuccess("Invoice uploaded successfully.");

      const updatedInvoices = await getInvoices();
      setInvoices(updatedInvoices);
    } catch (err) {
      setError(err.message || "Could not upload invoice.");
    } finally {
      setLoading(false);
    }
  }

  async function handleExtractInvoice(invoiceId) {
    setProcessingInvoiceId(invoiceId);
    setError("");
    setSuccess("");
    setSelectedInvoiceText(null);

    try {
      const result = await extractInvoiceText(invoiceId);

      const updatedInvoices = await getInvoices();
      setInvoices(updatedInvoices);

      if (result.extracted_text) {
        setSelectedInvoiceText({
          id: invoiceId,
          filename: result.invoice.original_filename,
          text: result.extracted_text,
        });

        setSuccess("PDF text extracted successfully.");
      } else {
        setError(
          result.invoice?.extraction_error ||
            "No embedded text found. OCR will be required."
        );
      }
    } catch (err) {
      setError(err.message || "Could not extract invoice text.");
    } finally {
      setProcessingInvoiceId(null);
    }
  }

  async function handleViewExtractedText(invoice) {
    setError("");
    setSuccess("");

    try {
      const result = await getInvoiceText(invoice.id);

      if (!result.extracted_text) {
        setError(
          result.extraction_error ||
            "No extracted text available. Extract the PDF first."
        );
        return;
      }

      setSelectedInvoiceText({
        id: invoice.id,
        filename: result.original_filename,
        text: result.extracted_text,
      });
    } catch (err) {
      setError(err.message || "Could not load extracted text.");
    }
  }

  async function handleAIExtract(invoiceId) {
    setProcessingAIInvoiceId(invoiceId);
    setError("");
    setSuccess("");
    setSelectedAIInvoice(null);

    try {
      const result = await extractInvoiceAI(invoiceId);

      const updatedInvoices = await getInvoices();
      setInvoices(updatedInvoices);

      if (result.ai_extraction_status === "COMPLETED") {
        const data = await getInvoiceAIData(invoiceId);

        setSelectedAIInvoice({
          id: invoiceId,
          ...data,
        });

        setSuccess("AI invoice extraction completed successfully.");
      } else {
        setError(
          result.ai_extraction_error ||
            result.message ||
            "AI extraction did not complete. Check the invoice status."
        );
      }
    } catch (err) {
      setError(err.message || "AI invoice extraction failed.");
    } finally {
      setProcessingAIInvoiceId(null);
    }
  }

  async function handleViewAIData(invoice) {
    setError("");
    setSuccess("");

    try {
      const data = await getInvoiceAIData(invoice.id);

      if (!data.ai_extracted_data) {
        setError(
          data.ai_extraction_error ||
            "No AI-extracted data available."
        );
        return;
      }

      setSelectedAIInvoice({
        id: invoice.id,
        ...data,
      });
    } catch (err) {
      setError(err.message || "Could not load AI-extracted data.");
    }
  }

  // Run automatic vendor matching for an AI-extracted invoice.
  async function handleMatchVendor(invoiceId) {
    setMatchingInvoiceId(invoiceId);
    setError("");
    setSuccess("");
    setSelectedVendorMatch(null);

    try {
      const result = await matchInvoiceVendor(invoiceId);

      const [updatedInvoices, matchData] = await Promise.all([
        getInvoices(),
        getInvoiceVendorMatch(invoiceId),
      ]);

      setInvoices(updatedInvoices);

      setSelectedVendorMatch({
        id: invoiceId,
        ...matchData,
        possible_matches: result.possible_matches || [],
      });

      setSuccess(
        result.vendor_match_message ||
          result.message ||
          "Vendor matching completed."
      );
    } catch (err) {
      setError(err.message || "Vendor matching failed.");
    } finally {
      setMatchingInvoiceId(null);
    }
  }

  // Load a previously saved vendor matching result.
  async function handleViewVendorMatch(invoice) {
    setError("");
    setSuccess("");
    setSelectedVendorMatch(null);

    try {
      const result = await getInvoiceVendorMatch(invoice.id);

      setSelectedVendorMatch({
        id: invoice.id,
        ...result,
      });
    } catch (err) {
      setError(err.message || "Could not load vendor matching result.");
    }
  }

  function formatFileSize(bytes) {
    if (!bytes) return "-";
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  }

  function updateBillField(e) {
    setBillForm({
      ...billForm,
      [e.target.name]: e.target.value,
    });
  }

  function openCreateBillForm() {
    setEditingBill(null);
    setBillForm(initialBillForm);
    setShowBillForm(true);
    setShowVendorForm(false);
    setSelectedBill(null);
    setBillDetails(null);
    setError("");
    setSuccess("");
  }

  function closeBillForm() {
    setShowBillForm(false);
    setEditingBill(null);
    setBillForm(initialBillForm);
  }

  async function handleCreateBill(e) {
    e.preventDefault();

    setLoading(true);
    setError("");
    setSuccess("");

    try {
      await createBill({
        ...billForm,
        vendor_id: Number(billForm.vendor_id),
        subtotal: Number(billForm.subtotal),
        tax_amount: Number(billForm.tax_amount || 0),
      });

      closeBillForm();
      setSuccess("Vendor bill created successfully.");
      await loadData();
    } catch (err) {
      setError(err.message || "Could not create vendor bill.");
    } finally {
      setLoading(false);
    }
  }

  async function openEditBill(bill) {
    setLoading(true);
    setError("");
    setSuccess("");

    try {
      const details = await getBillDetails(bill.id);

      if (details.status === "CANCELLED") {
        setError("Cancelled bills cannot be edited.");
        return;
      }

      setEditingBill(details);

      setBillForm({
        vendor_id: String(details.vendor_id),
        bill_number: details.bill_number || "",
        bill_date: details.bill_date,
        due_date: details.due_date,
        description: details.description || "",
        subtotal: String(details.subtotal),
        tax_amount: String(details.tax_amount || 0),
      });

      setShowBillForm(true);
      setShowVendorForm(false);
      setSelectedBill(null);
      setBillDetails(null);
    } catch (err) {
      setError(err.message || "Could not load bill for editing.");
    } finally {
      setLoading(false);
    }
  }

  async function handleUpdateBill(e) {
    e.preventDefault();

    if (!editingBill) return;

    setLoading(true);
    setError("");
    setSuccess("");

    try {
      await updateBill(editingBill.id, {
        ...billForm,
        vendor_id: Number(billForm.vendor_id),
        subtotal: Number(billForm.subtotal),
        tax_amount: Number(billForm.tax_amount || 0),
      });

      closeBillForm();
      setSuccess("Vendor bill updated successfully.");
      await loadData();
    } catch (err) {
      setError(err.message || "Could not update vendor bill.");
    } finally {
      setLoading(false);
    }
  }

  async function handleCancelBill(bill) {
    if (bill.payment_status === "CANCELLED") return;

    const confirmed = window.confirm(
      `Are you sure you want to cancel bill ${bill.bill_number}?`
    );

    if (!confirmed) return;

    setLoading(true);
    setError("");
    setSuccess("");

    try {
      await cancelBill(bill.id);
      setSuccess("Vendor bill cancelled successfully.");
      await loadData();
    } catch (err) {
      setError(err.message || "Could not cancel vendor bill.");
    } finally {
      setLoading(false);
    }
  }

  async function handleCreateVendor(e) {
    e.preventDefault();

    setLoading(true);
    setError("");
    setSuccess("");

    try {
      await createVendor({
        ...vendorForm,
        name: vendorForm.name.trim(),
        email: vendorForm.email.trim() || null,
        phone: vendorForm.phone.trim() || null,
        gstin: vendorForm.gstin.trim() || null,
      });

      setVendorForm(initialVendorForm);
      setShowVendorForm(false);
      setSuccess("Vendor created successfully.");

      await loadData();
    } catch (err) {
      setError(err.message || "Could not create vendor.");
    } finally {
      setLoading(false);
    }
  }

  function openEditVendor(vendor) {
    setEditingVendor(vendor);

    setVendorForm({
      name: vendor.name || "",
      email: vendor.email || "",
      phone: vendor.phone || "",
      gstin: vendor.gstin || "",
    });

    setShowVendorForm(true);
    setShowBillForm(false);
    setEditingBill(null);
    setSelectedBill(null);
    setBillDetails(null);
    setError("");
    setSuccess("");
  }

  async function handleUpdateVendor(e) {
    e.preventDefault();

    if (!editingVendor) return;

    setLoading(true);
    setError("");
    setSuccess("");

    try {
      await updateVendor(editingVendor.id, {
        ...vendorForm,
        name: vendorForm.name.trim(),
        email: vendorForm.email.trim() || null,
        phone: vendorForm.phone.trim() || null,
        gstin: vendorForm.gstin.trim() || null,
      });

      setEditingVendor(null);
      setVendorForm(initialVendorForm);
      setShowVendorForm(false);
      setSuccess("Vendor updated successfully.");

      await loadData();
    } catch (err) {
      setError(err.message || "Could not update vendor.");
    } finally {
      setLoading(false);
    }
  }

  async function handlePayment(e) {
    e.preventDefault();

    if (!selectedBill) return;

    const amount = Number(paymentForm.amount);

    if (
      amount <= 0 ||
      amount > Number(selectedBill.outstanding)
    ) {
      setError(
        "Enter a valid payment amount within the outstanding balance."
      );
      return;
    }

    setLoading(true);
    setError("");
    setSuccess("");

    try {
      await recordPayment(selectedBill.id, {
        ...paymentForm,
        amount,
      });

      setSelectedBill(null);
      setPaymentForm(initialPaymentForm);
      setSuccess("Payment recorded successfully.");

      await loadData();
    } catch (err) {
      setError(err.message || "Could not record payment.");
    } finally {
      setLoading(false);
    }
  }

  function openPaymentForm(bill) {
    setSelectedBill(bill);
    setBillDetails(null);
    setShowBillForm(false);
    setEditingBill(null);
    setPaymentForm(initialPaymentForm);
    setError("");
    setSuccess("");
  }

  async function handleViewDetails(bill) {
    setBillDetails(null);
    setSelectedBill(null);
    setDetailsLoading(true);
    setError("");
    setSuccess("");

    try {
      const data = await getBillDetails(bill.id);
      setBillDetails(data);
    } catch (err) {
      setError(err.message || "Could not load bill details.");
    } finally {
      setDetailsLoading(false);
    }
  }

  function closeBillDetails() {
    setBillDetails(null);
  }

  const filteredBills = bills.filter((bill) => {
    const search = searchTerm.toLowerCase();

    const matchesSearch =
      (bill.vendor || "").toLowerCase().includes(search) ||
      (bill.bill_number || "").toLowerCase().includes(search);

    const status = (bill.payment_status || "").toUpperCase();

    const matchesStatus =
      statusFilter === "ALL" || status === statusFilter;

    return matchesSearch && matchesStatus;
  });

  const billTotal =
    Number(billForm.subtotal || 0) +
    Number(billForm.tax_amount || 0);

  function formatCurrency(value) {
    return `₹${Number(value || 0).toLocaleString("en-IN", {
      minimumFractionDigits: 0,
      maximumFractionDigits: 2,
    })}`;
  }

  function getStatusClass(status) {
    return (status || "")
      .toLowerCase()
      .replace(/\s+/g, "-");
  }

  function renderAIInvoicePreview() {
    if (!selectedAIInvoice) return null;

    const data = selectedAIInvoice.ai_extracted_data || {};

    const fields = [
      ["Vendor Name", data.vendor_name],
      ["Vendor GSTIN", data.vendor_gstin],
      ["Invoice Number", data.invoice_number],
      ["Invoice Date", data.invoice_date],
      ["Due Date", data.due_date],
      ["PO Number", data.po_number],
      ["Currency", data.currency],
      ["Place of Supply", data.place_of_supply],
      ["Subtotal", data.subtotal],
      ["Discount", data.discount],
      ["Taxable Amount", data.taxable_amount],
      ["CGST", data.cgst_amount],
      ["SGST", data.sgst_amount],
      ["IGST", data.igst_amount],
      ["Cess", data.cess_amount],
      ["Round Off", data.round_off],
      ["Total Tax", data.total_tax],
      ["Grand Total", data.grand_total],
      ["Amount in Words", data.amount_in_words],
    ];

    return (
      <section className="table-card">
        <div className="section-header">
          <div>
            <h2>AI Extracted Invoice Details</h2>
            <p>Structured information extracted from the PDF</p>
          </div>

          <button onClick={() => setSelectedAIInvoice(null)}>
            Close
          </button>
        </div>

        <p>
          AI Extraction Status:{" "}
          <span className="status-badge completed">
            {selectedAIInvoice.ai_extraction_status || "COMPLETED"}
          </span>
        </p>

        <p>
          Model: {selectedAIInvoice.ai_extraction_model || "-"}
        </p>

        <div className="bill-details-grid">
          {fields.map(([label, value]) => (
            <p key={label}>
              {label}: <strong>{value ?? "-"}</strong>
            </p>
          ))}
        </div>

        <h3>Invoice Line Items</h3>

        <table>
          <thead>
            <tr>
              <th>Description</th>
              <th>HSN/SAC</th>
              <th>Quantity</th>
              <th>Unit</th>
              <th>Rate</th>
              <th>Taxable Amount</th>
              <th>Total Amount</th>
            </tr>
          </thead>

          <tbody>
            {(data.line_items || []).map((item, index) => (
              <tr key={index}>
                <td>{item.description || "-"}</td>
                <td>{item.hsn_sac || "-"}</td>
                <td>{item.quantity ?? "-"}</td>
                <td>{item.unit || "-"}</td>
                <td>{item.rate ?? "-"}</td>
                <td>{item.taxable_amount ?? "-"}</td>
                <td>{item.total_amount ?? "-"}</td>
              </tr>
            ))}

            {(!data.line_items || data.line_items.length === 0) && (
              <tr>
                <td colSpan="7">No line items extracted.</td>
              </tr>
            )}
          </tbody>
        </table>

        <h3>Complete AI Extraction Data</h3>

        <pre
          style={{
            whiteSpace: "pre-wrap",
            overflowWrap: "anywhere",
            maxHeight: "400px",
            overflowY: "auto",
            padding: "16px",
            background: "#f5f5f5",
            borderRadius: "8px",
            fontSize: "13px",
          }}
        >
          {JSON.stringify(data, null, 2)}
        </pre>
      </section>
    );
  }

  function renderVendorMatchPreview() {
    if (!selectedVendorMatch) return null;

    const matchedVendor = selectedVendorMatch.matched_vendor;
    const possibleMatches = selectedVendorMatch.possible_matches || [];

    return (
      <section className="table-card">
        <div className="section-header">
          <div>
            <h2>Vendor Matching Result</h2>
            <p>Invoice ID: {selectedVendorMatch.id}</p>
          </div>

          <button onClick={() => setSelectedVendorMatch(null)}>
            Close
          </button>
        </div>

        <div className="bill-details-grid">
          <p>
            Matching Status:{" "}
            <strong>
              {selectedVendorMatch.vendor_match_status || "-"}
            </strong>
          </p>

          <p>
            Matching Method:{" "}
            <strong>
              {selectedVendorMatch.vendor_match_method || "-"}
            </strong>
          </p>

          <p>
            Message:{" "}
            <strong>
              {selectedVendorMatch.vendor_match_message || "-"}
            </strong>
          </p>
        </div>

        {matchedVendor ? (
          <>
            <h3>Matched Vendor</h3>
            <div className="bill-details-grid">
              <p>
                Vendor ID: <strong>{matchedVendor.id}</strong>
              </p>
              <p>
                Vendor Name: <strong>{matchedVendor.name || "-"}</strong>
              </p>
              <p>
                GSTIN: <strong>{matchedVendor.gstin || "-"}</strong>
              </p>
            </div>
          </>
        ) : (
          <p>No vendor was automatically matched.</p>
        )}

        {possibleMatches.length > 0 && (
          <>
            <h3>Possible Matches for Review</h3>
            <table>
              <thead>
                <tr>
                  <th>Vendor ID</th>
                  <th>Vendor Name</th>
                  <th>GSTIN</th>
                </tr>
              </thead>
              <tbody>
                {possibleMatches.map((vendor) => (
                  <tr key={vendor.id}>
                    <td>{vendor.id}</td>
                    <td>{vendor.name || "-"}</td>
                    <td>{vendor.gstin || "-"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        )}
      </section>
    );
  }

  return (
    <div className="app-layout">
      {/* SIDEBAR */}
      <aside className="sidebar">
        <div className="brand-lockup">
          <div className="brand-mark brand-logo">
            <img src="https://www.amaavigo.com/public/images/seomodules/meta_image/13/logoimg.jpg" alt="Amaavigo logo" />
          </div>
          <div className="brand-copy">
            <h2>Amaavigo</h2>
            <p>FINANCE WORKSPACE</p>
          </div>
        </div>

        <div className="sidebar-section-label">WORKSPACE</div>
        <nav className="sidebar-nav">
          <div className={`nav-item ${activePage === "payables" ? "active" : ""}`} onClick={() => navigateTo("payables")}>
            <span className="nav-icon">▤</span><span>Accounts Payable</span>
          </div>
          <div className={`nav-item ${activePage === "vendors" ? "active" : ""}`} onClick={() => navigateTo("vendors")}>
            <span className="nav-icon">♧</span><span>Vendor Management</span>
          </div>
          <div className={`nav-item ${activePage === "clients" ? "active" : ""}`} onClick={() => navigateTo("clients")}>
            <span className="nav-icon">◎</span><span>Client Management</span>
          </div>
          <div className={`nav-item ${activePage === "proformas" ? "active" : ""}`} onClick={() => navigateTo("proformas")}>
            <span className="nav-icon">▧</span><span>Proforma Invoices</span>
          </div>
          <div className={`nav-item ${activePage === "receivables" ? "active" : ""}`} onClick={() => navigateTo("receivables")}>
            <span className="nav-icon">₹</span><span>Accounts Receivable</span>
          </div>
        </nav>
        <FinanceNav />

        <div className="sidebar-footer">
          <span className="sidebar-footer-dot"></span>
          <div><strong>Workspace active</strong><small>Finance operations</small></div>
        </div>
      </aside>

      {/* MAIN CONTENT */}
      <main className="main-content">
        <header className="page-header">
          <div>
            <div className="page-title-copy">
            <div className="page-eyebrow">FINANCE OPERATIONS / WORKSPACE</div>
            <h1>
              {activePage === "payables"
                ? "Accounts Payable"
                : activePage === "vendors"
                ? "Vendor Management"
                : activePage === "clients"
                ? "Client Management"
                : activePage === "proformas"
                ? "Proforma Invoices"
                : "Accounts Receivable"}
            </h1>

            <p>
              {activePage === "payables"
                ? "Manage vendor bills and payments"
                : activePage === "vendors"
                ? "Manage your vendors and vendor information"
                : activePage === "clients"
                ? "Manage your clients and onboarding information"
                : activePage === "proformas"
                ? "Create and manage client proforma invoices"
                : "Monitor customer invoices and outstanding collections"}
            </p>
            </div>
          </div>

          {activePage === "payables" && (
            <div className="bill-actions">
              <input
                id="invoice-file-input"
                type="file"
                accept=".pdf,application/pdf"
                onChange={handleInvoiceFileChange}
                style={{ display: "none" }}
              />
              <button
                type="button"
                onClick={() => document.getElementById("invoice-file-input")?.click()}
                disabled={loading}
              >
                {loading ? "Uploading..." : "+ Upload Invoice PDF"}
              </button>
              <button onClick={openCreateBillForm}>
                + Create Vendor Bill
              </button>
            </div>
          )}

          {activePage === "vendors" && (
            <button
              onClick={() => {
                setEditingVendor(null);
                setVendorForm(initialVendorForm);
                setShowVendorForm(!showVendorForm);
                setError("");
                setSuccess("");
              }}
            >
              {showVendorForm ? "Close Form" : "+ Add Vendor"}
            </button>
          )}

          <div className="header-user">
            <div className="header-user-avatar">A</div>
            <div><strong>Accounts team</strong><span>Finance workspace</span></div>
          </div>
        </header>

        {error && <p className="error-message">{error}</p>}
        {success && <p className="success-message">{success}</p>}


        {activePage === "receivables" && (() => {
          const today = new Date();
          today.setHours(0, 0, 0, 0);
          const filteredInvoices = arInvoices.filter((invoice) => {
            const term = arSearch.trim().toLowerCase();
            const matchesSearch = !term ||
              String(invoice.invoice_number || "").toLowerCase().includes(term) ||
              String(invoice.client_name || "").toLowerCase().includes(term);
            const matchesStatus = arStatusFilter === "ALL" || invoice.status === arStatusFilter;
            return matchesSearch && matchesStatus;
          });
          const outstanding = arInvoices.reduce((sum, item) => sum + Number(item.outstanding_amount || 0), 0);
          const overdue = arInvoices.filter(item => item.status === "OVERDUE").reduce((sum, item) => sum + Number(item.outstanding_amount || 0), 0);
          const dueSoon = arInvoices.filter(item => {
            const due = new Date(item.due_date + "T00:00:00");
            const days = Math.ceil((due - today) / 86400000);
            return Number(item.outstanding_amount) > 0 && days >= 0 && days <= 7;
          }).reduce((sum, item) => sum + Number(item.outstanding_amount || 0), 0);
          const collected = arInvoices.reduce((sum, item) => sum + Number(item.amount_received || 0), 0);
          const currency = (value, code = "INR") => new Intl.NumberFormat("en-IN", { style: "currency", currency: code, maximumFractionDigits: 2 }).format(value);
          const ageing = [
            { label: "Not yet due", amount: 0 },
            { label: "1–30 days", amount: 0 },
            { label: "31–60 days", amount: 0 },
            { label: "61–90 days", amount: 0 },
            { label: "90+ days", amount: 0 },
          ];
          arInvoices.forEach(item => {
            const balance = Number(item.outstanding_amount || 0);
            if (balance <= 0 || item.status === "CANCELLED") return;
            const due = new Date(item.due_date + "T00:00:00");
            const days = Math.floor((today - due) / 86400000);
            if (days <= 0) ageing[0].amount += balance;
            else if (days <= 30) ageing[1].amount += balance;
            else if (days <= 60) ageing[2].amount += balance;
            else if (days <= 90) ageing[3].amount += balance;
            else ageing[4].amount += balance;
          });
          const statusClass = (status) => status === "PAID" ? "paid" : status === "OVERDUE" ? "overdue" : status === "PARTIALLY_PAID" ? "partially-paid" : status === "CANCELLED" ? "cancelled" : "upcoming";
          return (
            <>
              <div className="stats-grid">
                <div className="stat-card"><p>Total Outstanding</p><h2>{currency(outstanding)}</h2></div>
                <div className="stat-card"><p>Overdue Outstanding</p><h2>{currency(overdue)}</h2></div>
                <div className="stat-card"><p>Due in Next 7 Days</p><h2>{currency(dueSoon)}</h2></div>
                <div className="stat-card"><p>Total Received</p><h2>{currency(collected)}</h2></div>
              </div>
              <section className="table-card">
                <div className="section-header">
                  <div><h2>Receivables Ageing</h2><p>Outstanding balances grouped by days past due date</p></div>
                </div>
                <div className="ar-ageing-grid">
                  {ageing.map(bucket => <div className="ar-ageing-item" key={bucket.label}><span>{bucket.label}</span><strong>{currency(bucket.amount)}</strong></div>)}
                </div>
              </section>
              <section className="table-card">
                <div className="section-header">
                  <div><h2>Collection Reminder Approvals</h2><p>Review drafts before any email is sent</p></div>
                  <button type="button" onClick={async () => { try { await refreshARReminders(); } catch (err) { setError(err.message); } }}>Refresh Reminders</button>
                </div>
                <table>
                  <thead><tr><th>Invoice</th><th>Stage</th><th>Recipient</th><th>Scheduled</th><th>Status</th><th>Actions</th></tr></thead>
                  <tbody>
                    {arReminders.map(reminder => <tr key={reminder.id}>
                      <td>{reminder.subject.split(": ").slice(1).join(": ") || reminder.invoice_id}</td>
                      <td>{reminder.reminder_stage.replaceAll("_", " ")}</td>
                      <td>{reminder.recipient_email || "Email missing"}</td>
                      <td>{reminder.scheduled_for}</td>
                      <td><span className="status-badge upcoming">{reminder.status.replaceAll("_", " ")}</span></td>
                      <td>
                        <div className="bill-actions">
                          {["DRAFT", "NEEDS_EMAIL", "REJECTED"].includes(reminder.status) && <button type="button" onClick={() => handleEditARReminder(reminder)}>Edit</button>}
                          {reminder.status === "DRAFT" && <button type="button" onClick={() => handleApproveARReminder(reminder)}>Approve</button>}
                          {["DRAFT", "NEEDS_EMAIL"].includes(reminder.status) && <button type="button" onClick={() => handleRejectARReminder(reminder)}>Reject</button>}
                          {reminder.status === "APPROVED" && <button type="button" onClick={() => handleSendARReminder(reminder)}>Send Email</button>}
                        </div>
                      </td>
                    </tr>)}
                    {arReminders.length === 0 && <tr><td colSpan="6">No reminder drafts available.</td></tr>}
                  </tbody>
                </table>
                <p className="muted">Emails are sent only after approval and a separate Send Email action. SMTP configuration is required.</p>
              </section>
              {selectedARInvoice && (
                <section className="form-card">
                  <div className="section-header"><div><h2>Invoice Details – {selectedARInvoice.invoice_number}</h2><p>{selectedARInvoice.client_name}</p></div><button type="button" onClick={() => setSelectedARInvoice(null)}>Close</button></div>
                  <div className="bill-details-grid">
                    <p>Invoice Date: <strong>{selectedARInvoice.invoice_date}</strong></p>
                    <p>Due Date: <strong>{selectedARInvoice.due_date}</strong></p>
                    <p>Source: <strong>{selectedARInvoice.source_system}</strong></p>
                    <p>Invoice Amount: <strong>{currency(Number(selectedARInvoice.invoice_amount), selectedARInvoice.currency)}</strong></p>
                    <p>Amount Received: <strong>{currency(Number(selectedARInvoice.amount_received), selectedARInvoice.currency)}</strong></p>
                    <p>Outstanding: <strong>{currency(Number(selectedARInvoice.outstanding_amount), selectedARInvoice.currency)}</strong></p>
                    <p>Status: <strong>{selectedARInvoice.status}</strong></p>
                    <p>Days Overdue: <strong>{selectedARInvoice.days_overdue || 0}</strong></p>
                    <p>Notes: <strong>{selectedARInvoice.notes || "-"}</strong></p>
                  </div>
                </section>
              )}
              <section className="table-card">
                <div className="section-header">
                  <div><h2>Receivable Invoices</h2><p>{filteredInvoices.length} invoices</p></div>
                  <button type="button" onClick={loadARData}>Refresh</button>
                </div>
                <div className="bill-filters ar-filters">
                  <input placeholder="Search invoice or client..." value={arSearch} onChange={e => setArSearch(e.target.value)} />
                  <select value={arStatusFilter} onChange={e => setArStatusFilter(e.target.value)}>
                    <option value="ALL">All statuses</option>
                    <option value="OPEN">Open</option>
                    <option value="PARTIALLY_PAID">Partially paid</option>
                    <option value="OVERDUE">Overdue</option>
                    <option value="PAID">Paid</option>
                    <option value="CANCELLED">Cancelled</option>
                  </select>
                </div>
                {detailsLoading && <p className="muted">Loading invoice details...</p>}
                <table>
                  <thead><tr><th>Invoice Number</th><th>Client</th><th>Invoice Date</th><th>Due Date</th><th>Invoice Amount</th><th>Outstanding</th><th>Status</th><th>Action</th></tr></thead>
                  <tbody>
                    {filteredInvoices.map(item => <tr key={item.id}>
                      <td>{item.invoice_number}</td><td>{item.client_name}</td><td>{item.invoice_date}</td><td>{item.due_date}</td>
                      <td>{currency(Number(item.invoice_amount), item.currency)}</td><td>{currency(Number(item.outstanding_amount), item.currency)}</td>
                      <td><span className={`status-badge ${statusClass(item.status)}`}>{item.status.replaceAll("_", " ")}</span></td>
                      <td><button type="button" onClick={() => openARInvoice(item)}>View</button></td>
                    </tr>)}
                    {filteredInvoices.length === 0 && <tr><td colSpan="8">No receivable invoices found.</td></tr>}
                  </tbody>
                </table>
              </section>
            </>
          );
        })()}

        {/* ACCOUNTS PAYABLE PAGE */}
        {activePage === "payables" && (
          <>
            {showBillForm && (
              <section className="form-card">
                <h2>
                  {editingBill ? "Edit Vendor Bill" : "Create Vendor Bill"}
                </h2>

                <form
                  onSubmit={
                    editingBill ? handleUpdateBill : handleCreateBill
                  }
                >
                  <label>Vendor</label>

                  <select
                    name="vendor_id"
                    value={billForm.vendor_id}
                    onChange={updateBillField}
                    required
                  >
                    <option value="">Select vendor</option>
                    {vendors.map((vendor) => (
                      <option key={vendor.id} value={vendor.id}>
                        {vendor.name}
                      </option>
                    ))}
                  </select>

                  <label>Bill Number</label>
                  <input
                    name="bill_number"
                    value={billForm.bill_number}
                    onChange={updateBillField}
                    required
                  />

                  <div className="form-grid">
                    <div>
                      <label>Bill Date</label>
                      <input
                        type="date"
                        name="bill_date"
                        value={billForm.bill_date}
                        onChange={updateBillField}
                        required
                      />
                    </div>

                    <div>
                      <label>Due Date</label>
                      <input
                        type="date"
                        name="due_date"
                        value={billForm.due_date}
                        onChange={updateBillField}
                        required
                      />
                    </div>
                  </div>

                  <label>Description</label>
                  <input
                    name="description"
                    value={billForm.description}
                    onChange={updateBillField}
                    placeholder="Enter bill description"
                  />

                  <div className="form-grid">
                    <div>
                      <label>Subtotal (₹)</label>
                      <input
                        type="number"
                        min="0.01"
                        step="0.01"
                        name="subtotal"
                        value={billForm.subtotal}
                        onChange={updateBillField}
                        required
                      />
                    </div>

                    <div>
                      <label>Tax Amount (₹)</label>
                      <input
                        type="number"
                        min="0"
                        step="0.01"
                        name="tax_amount"
                        value={billForm.tax_amount}
                        onChange={updateBillField}
                      />
                    </div>
                  </div>

                  <h3>Total: {formatCurrency(billTotal)}</h3>

                  <button type="submit" disabled={loading}>
                    {loading
                      ? "Saving..."
                      : editingBill
                      ? "Update Vendor Bill"
                      : "Save Vendor Bill"}
                  </button>

                  <button
                    type="button"
                    onClick={closeBillForm}
                    disabled={loading}
                  >
                    Cancel
                  </button>
                </form>
              </section>
            )}

            {selectedBill && (
              <section className="form-card">
                <h2>Record Payment</h2>

                <p>
                  Vendor: <strong>{selectedBill.vendor}</strong>
                </p>

                <p>
                  Bill: <strong>{selectedBill.bill_number}</strong>
                </p>

                <p>
                  Outstanding:{" "}
                  <strong>
                    {formatCurrency(selectedBill.outstanding)}
                  </strong>
                </p>

                <form onSubmit={handlePayment}>
                  <label>Payment Amount (₹)</label>
                  <input
                    type="number"
                    min="0.01"
                    max={selectedBill.outstanding}
                    step="0.01"
                    required
                    value={paymentForm.amount}
                    onChange={(e) =>
                      setPaymentForm({
                        ...paymentForm,
                        amount: e.target.value,
                      })
                    }
                  />

                  <label>Payment Date</label>
                  <input
                    type="date"
                    required
                    value={paymentForm.payment_date}
                    onChange={(e) =>
                      setPaymentForm({
                        ...paymentForm,
                        payment_date: e.target.value,
                      })
                    }
                  />

                  <label>Payment Method</label>
                  <select
                    value={paymentForm.payment_method}
                    onChange={(e) =>
                      setPaymentForm({
                        ...paymentForm,
                        payment_method: e.target.value,
                      })
                    }
                  >
                    <option value="BANK TRANSFER">Bank Transfer</option>
                    <option value="UPI">UPI</option>
                    <option value="CHEQUE">Cheque</option>
                    <option value="CASH">Cash</option>
                  </select>

                  <label>Reference / UTR Number</label>
                  <input
                    value={paymentForm.reference}
                    onChange={(e) =>
                      setPaymentForm({
                        ...paymentForm,
                        reference: e.target.value,
                      })
                    }
                    placeholder="Enter transaction reference"
                  />

                  <button type="submit" disabled={loading}>
                    {loading ? "Saving..." : "Save Payment"}
                  </button>

                  <button
                    type="button"
                    onClick={() => setSelectedBill(null)}
                  >
                    Cancel
                  </button>
                </form>
              </section>
            )}

            {detailsLoading && (
              <section className="form-card">
                <p>Loading bill details...</p>
              </section>
            )}

            {billDetails && (
              <section className="table-card">
                <div className="section-header">
                  <h2>Bill Details</h2>
                  <button onClick={closeBillDetails}>
                    Close Details
                  </button>
                </div>

                <div className="bill-details-grid">
                  <p>Vendor: <strong>{billDetails.vendor}</strong></p>
                  <p>Bill Number: <strong>{billDetails.bill_number}</strong></p>
                  <p>Bill Date: <strong>{billDetails.bill_date}</strong></p>
                  <p>Due Date: <strong>{billDetails.due_date}</strong></p>
                  <p>Description: <strong>{billDetails.description || "-"}</strong></p>
                  <p>Subtotal: <strong>{formatCurrency(billDetails.subtotal)}</strong></p>
                  <p>Tax Amount: <strong>{formatCurrency(billDetails.tax_amount)}</strong></p>
                  <p>Total Amount: <strong>{formatCurrency(billDetails.total_amount)}</strong></p>
                  <p>Paid Amount: <strong>{formatCurrency(billDetails.paid_amount)}</strong></p>
                  <p>Outstanding: <strong>{formatCurrency(billDetails.outstanding)}</strong></p>
                  <p>
                    Bill Status:{" "}
                    <strong>{billDetails.status || "APPROVED"}</strong>
                  </p>
                </div>

                <h3>Payment History</h3>

                <table>
                  <thead>
                    <tr>
                      <th>Payment Date</th>
                      <th>Amount</th>
                      <th>Payment Method</th>
                      <th>Reference / UTR</th>
                    </tr>
                  </thead>

                  <tbody>
                    {(billDetails.payments || []).map((payment) => (
                      <tr key={payment.id}>
                        <td>{payment.payment_date}</td>
                        <td>{formatCurrency(payment.amount)}</td>
                        <td>{payment.payment_method || "-"}</td>
                        <td>{payment.reference || "-"}</td>
                      </tr>
                    ))}

                    {(!billDetails.payments ||
                      billDetails.payments.length === 0) && (
                      <tr>
                        <td colSpan="4">No payments recorded yet.</td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </section>
            )}

            {reviewInvoiceId && (
              <section className="form-card">
                <div className="section-header">
                  <div>
                    <h2>Review Vendor Invoice</h2>
                    <p>Check and correct the extracted details before approval.</p>
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      setReviewInvoiceId(null);
                      setInvoiceReview(null);
                    }}
                  >
                    Close
                  </button>
                </div>

                {reviewLoading && !invoiceReview ? (
                  <p>Loading invoice review...</p>
                ) : (
                  <form onSubmit={handleSaveInvoiceReview}>
                    <label>Vendor</label>
                    <select
                      value={reviewVendorId}
                      onChange={(e) => setReviewVendorId(e.target.value)}
                      required
                    >
                      <option value="">Select vendor</option>
                      {vendors.map((vendor) => (
                        <option key={vendor.id} value={vendor.id}>
                          {vendor.name}{vendor.gstin ? ` — ${vendor.gstin}` : ""}
                        </option>
                      ))}
                    </select>
                    <p className="muted">
                      If the correct vendor is not listed, add it under Vendor Management, then return here.
                    </p>

                    <div className="form-grid">
                      <div>
                        <label>Invoice Number</label>
                        <input name="invoice_number" value={reviewForm.invoice_number || ""} onChange={updateReviewField} required />
                      </div>
                      <div>
                        <label>Currency</label>
                        <input name="currency" value={reviewForm.currency || ""} onChange={updateReviewField} maxLength="3" required />
                      </div>
                      <div>
                        <label>Invoice Date</label>
                        <input type="date" name="invoice_date" value={reviewForm.invoice_date || ""} onChange={updateReviewField} required />
                      </div>
                      <div>
                        <label>Due Date</label>
                        <input type="date" name="due_date" value={reviewForm.due_date || ""} onChange={updateReviewField} required />
                      </div>
                      <div>
                        <label>Taxable Amount</label>
                        <input type="number" min="0.01" step="0.01" name="taxable_amount" value={reviewForm.taxable_amount ?? ""} onChange={updateReviewField} required />
                      </div>
                      <div>
                        <label>Total Tax</label>
                        <input type="number" min="0" step="0.01" name="total_tax" value={reviewForm.total_tax ?? ""} onChange={updateReviewField} required />
                      </div>
                      <div>
                        <label>Grand Total</label>
                        <input type="number" min="0.01" step="0.01" name="grand_total" value={reviewForm.grand_total ?? ""} onChange={updateReviewField} required />
                      </div>
                    </div>

                    <label>Description (optional)</label>
                    <input name="description" value={reviewForm.description || ""} onChange={updateReviewField} placeholder="Invoice description" />

                    <div className="bill-actions">
                      <button type="submit" disabled={reviewLoading}>
                        {reviewLoading ? "Saving..." : "Save Review"}
                      </button>
                      <button
                        type="button"
                        onClick={handleApproveInvoice}
                        disabled={reviewLoading || invoiceReview?.review_status !== "READY_FOR_APPROVAL"}
                      >
                        {reviewLoading ? "Please wait..." : "Approve & Create Vendor Bill"}
                      </button>
                    </div>
                    <p className="muted">
                      Approval creates the official Vendor Bill. Uploading or extracting an invoice does not create a bill.
                    </p>
                  </form>
                )}
              </section>
            )}

            <section className="table-card">
              <div className="section-header">
                <div>
                  <h2>Uploaded Vendor Invoices</h2>
                  <p>Invoices are extracted and validated automatically after upload.</p>
                </div>
                <span>{invoices.length} documents</span>
              </div>
              <table>
                <thead>
                  <tr>
                    <th>PDF</th>
                    <th>Uploaded</th>
                    <th>Automation Status</th>
                    <th>Validation</th>
                    <th>Vendor Match</th>
                    <th>Action</th>
                  </tr>
                </thead>
                <tbody>
                  {invoices.map((invoice) => {
                    const automationStatus = String(invoice.automation_status || invoice.processing_status || "QUEUED").toUpperCase();
                    const isApproved = Boolean(invoice.approved_vendor_bill_id) || invoice.review_status === "APPROVED";
                    const canReview = ["COMPLETED", "REVIEW_REQUIRED"].includes(automationStatus) &&
                      invoice.ai_extraction_status === "COMPLETED" && !isApproved;
                    return (
                      <tr key={invoice.id}>
                        <td>
                          <a
                            href={getInvoiceFileUrl(invoice.id)}
                            target="_blank"
                            rel="noreferrer"
                          >
                            {invoice.original_filename || `Invoice #${invoice.id}`}
                          </a>
                        </td>
                        <td>{invoice.uploaded_at ? new Date(invoice.uploaded_at).toLocaleDateString("en-IN") : "-"}</td>
                        <td><span className={`status-badge ${getStatusClass(automationStatus)}`}>{automationStatus}</span></td>
                        <td>{invoice.validation_status || "PENDING"}</td>
                        <td>{invoice.vendor_match_status || "PENDING"}</td>
                        <td className="bill-actions">
                          {isApproved ? (
                            <span className="status-badge completed">Approved</span>
                          ) : canReview ? (
                            <button type="button" onClick={() => openInvoiceReview(invoice)}>Review & Approve</button>
                          ) : (
                            <span className="muted">Processing...</span>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                  {invoices.length === 0 && (
                    <tr><td colSpan="6">No invoices uploaded yet. Use “Upload Invoice PDF” to begin.</td></tr>
                  )}
                </tbody>
              </table>
            </section>

            <section className="stats-grid">
              <div className="stat-card">
                <p>Total Outstanding</p>
                <h2>{formatCurrency(dashboard.total_outstanding)}</h2>
              </div>

              <div className="stat-card">
                <p>Overdue</p>
                <h2>{formatCurrency(dashboard.overdue_amount)}</h2>
              </div>

              <div className="stat-card">
                <p>Due Soon</p>
                <h2>{formatCurrency(dashboard.due_soon)}</h2>
              </div>

              <div className="stat-card">
                <p>Paid This Month</p>
                <h2>{formatCurrency(dashboard.paid_this_month)}</h2>
              </div>
            </section>

            <section className="table-card">
              <div className="section-header">
                <h2>Vendor Bills</h2>

                <div className="bill-filters">
                  <input
                    type="text"
                    placeholder="Search vendor or bill number..."
                    value={searchTerm}
                    onChange={(e) => setSearchTerm(e.target.value)}
                  />

                  <select
                    value={statusFilter}
                    onChange={(e) => setStatusFilter(e.target.value)}
                  >
                    <option value="ALL">All Statuses</option>
                    <option value="UNPAID">Unpaid</option>
                    <option value="PARTIALLY PAID">Partially Paid</option>
                    <option value="PAID">Paid</option>
                    <option value="OVERDUE">Overdue</option>
                    <option value="CANCELLED">Cancelled</option>
                  </select>
                </div>
              </div>

              <table>
                <thead>
                  <tr>
                    <th>Vendor</th>
                    <th>Bill Number</th>
                    <th>Bill Date</th>
                    <th>Due Date</th>
                    <th>Due Indicator</th>
                    <th>Amount</th>
                    <th>Paid</th>
                    <th>Outstanding</th>
                    <th>Payment Status</th>
                    <th>Actions</th>
                  </tr>
                </thead>

                <tbody>
                  {filteredBills.map((bill) => {
                    const isCancelled =
                      bill.payment_status === "CANCELLED";
                    const hasPayments = Number(bill.paid_amount) > 0;

                    return (
                      <tr key={bill.id}>
                        <td>{bill.vendor}</td>
                        <td>{bill.bill_number}</td>
                        <td>{bill.bill_date}</td>
                        <td>{bill.due_date}</td>

                        <td>
                          <span
                            className={`status-badge ${getStatusClass(
                              bill.due_status
                            )}`}
                          >
                            {bill.due_status || "-"}
                          </span>
                        </td>

                        <td>{formatCurrency(bill.total_amount)}</td>
                        <td>{formatCurrency(bill.paid_amount)}</td>
                        <td>{formatCurrency(bill.outstanding)}</td>

                        <td>
                          <span
                            className={`status-badge ${getStatusClass(
                              bill.payment_status
                            )}`}
                          >
                            {bill.payment_status}
                          </span>
                        </td>

                        <td className="bill-actions">
                          <button onClick={() => handleViewDetails(bill)}>
                            View
                          </button>

                          {!isCancelled && (
                            <>
                              <button onClick={() => openEditBill(bill)}>
                                Edit
                              </button>

                              {Number(bill.outstanding) > 0 && (
                                <button onClick={() => openPaymentForm(bill)}>
                                  Pay
                                </button>
                              )}

                              {!hasPayments && (
                                <button
                                  onClick={() => handleCancelBill(bill)}
                                  disabled={loading}
                                >
                                  Cancel Bill
                                </button>
                              )}
                            </>
                          )}
                        </td>
                      </tr>
                    );
                  })}

                  {filteredBills.length === 0 && (
                    <tr>
                      <td colSpan="10">No vendor bills found.</td>
                    </tr>
                  )}
                </tbody>
              </table>
            </section>
          </>
        )}

        {/* VENDOR MANAGEMENT PAGE */}
        {activePage === "vendors" && (
          <section className="table-card vendor-section">
            {showVendorForm && (
              <div className="form-card">
                <h2>
                  {editingVendor ? "Edit Vendor" : "Add New Vendor"}
                </h2>

                <form
                  onSubmit={
                    editingVendor
                      ? handleUpdateVendor
                      : handleCreateVendor
                  }
                >
                  <label>Vendor Name</label>
                  <input
                    required
                    value={vendorForm.name}
                    onChange={(e) =>
                      setVendorForm({
                        ...vendorForm,
                        name: e.target.value,
                      })
                    }
                    placeholder="Vendor name"
                  />

                  <div className="form-grid">
                    <div>
                      <label>Email</label>
                      <input
                        type="email"
                        value={vendorForm.email}
                        onChange={(e) =>
                          setVendorForm({
                            ...vendorForm,
                            email: e.target.value,
                          })
                        }
                        placeholder="vendor@example.com"
                      />
                    </div>

                    <div>
                      <label>Phone</label>
                      <input
                        value={vendorForm.phone}
                        onChange={(e) =>
                          setVendorForm({
                            ...vendorForm,
                            phone: e.target.value,
                          })
                        }
                        placeholder="Phone number"
                      />
                    </div>
                  </div>

                  <label>GSTIN</label>
                  <input
                    value={vendorForm.gstin}
                    onChange={(e) =>
                      setVendorForm({
                        ...vendorForm,
                        gstin: e.target.value,
                      })
                    }
                    placeholder="GSTIN"
                  />

                  <button type="submit" disabled={loading}>
                    {loading
                      ? "Saving..."
                      : editingVendor
                      ? "Update Vendor"
                      : "Save Vendor"}
                  </button>

                  <button
                    type="button"
                    onClick={() => {
                      setShowVendorForm(false);
                      setEditingVendor(null);
                      setVendorForm(initialVendorForm);
                    }}
                    disabled={loading}
                  >
                    Cancel
                  </button>
                </form>
              </div>
            )}

            <div className="section-header">
              <h2>Vendor List</h2>
              <span>{vendors.length} vendors</span>
            </div>

            <table>
              <thead>
                <tr>
                  <th>Vendor Name</th>
                  <th>Email</th>
                  <th>Phone</th>
                  <th>GSTIN</th>
                  <th>Action</th>
                </tr>
              </thead>

              <tbody>
                {vendors.map((vendor) => (
                  <tr key={vendor.id}>
                    <td>{vendor.name}</td>
                    <td>{vendor.email || "-"}</td>
                    <td>{vendor.phone || "-"}</td>
                    <td>{vendor.gstin || "-"}</td>
                    <td>
                      <button onClick={() => openEditVendor(vendor)}>
                        Edit
                      </button>
                    </td>
                  </tr>
                ))}

                {vendors.length === 0 && (
                  <tr>
                    <td colSpan="5">No vendors found.</td>
                  </tr>
                )}
              </tbody>
            </table>
          </section>
        )}


        {activePage === "proformas" && (
          <section className="table-card">
            <div className="section-header">
              <div><h2>Proforma Invoices</h2><p>Prepare non-tax proforma invoices for your clients</p></div>
              <button type="button" onClick={() => setShowProformaForm(!showProformaForm)}>{showProformaForm ? "Close" : "+ Create Proforma"}</button>
            </div>
            {showProformaForm && (
              <form className="form-card" onSubmit={async (e) => {
                e.preventDefault(); setLoading(true); setError(""); setSuccess("");
                try {
                  const payload = { ...proformaForm, client_id: Number(proformaForm.client_id), valid_until: proformaForm.valid_until || null, lines: proformaForm.lines.map(line => ({...line, quantity: Number(line.quantity), unit_price: Number(line.unit_price), discount_amount: Number(line.discount_amount || 0), tax_rate: Number(line.tax_rate || 0)})) };
                  const created = await createProforma(payload);
                  setSuccess("Proforma invoice " + created.invoice_number + " created.");
                  setShowProformaForm(false);
                  setProformaForm({ client_id: "", issue_date: new Date().toISOString().slice(0, 10), valid_until: "", currency: "INR", reference: "", payment_terms: "", notes: "", lines: [{ description: "", quantity: "1", unit_price: "0", discount_amount: "0", tax_rate: "0" }] });
                  await loadData();
                } catch (err) { setError(err.message || "Could not create proforma invoice."); }
                finally { setLoading(false); }
              }}>
                <div className="form-grid">
                  <div><label>Client *</label><select required value={proformaForm.client_id} onChange={e => setProformaForm({...proformaForm, client_id:e.target.value})}><option value="">Select client</option>{clients.map(c => <option key={c.id} value={c.id}>{c.legal_name} ({c.client_code})</option>)}</select></div>
                  <div><label>Currency</label><input maxLength="3" value={proformaForm.currency} onChange={e=>setProformaForm({...proformaForm,currency:e.target.value.toUpperCase()})}/></div>
                  <div><label>Issue Date *</label><input type="date" required value={proformaForm.issue_date} onChange={e=>setProformaForm({...proformaForm,issue_date:e.target.value})}/></div>
                  <div><label>Valid Until</label><input type="date" value={proformaForm.valid_until} onChange={e=>setProformaForm({...proformaForm,valid_until:e.target.value})}/></div>
                  <div><label>Reference (PO / Contract)</label><input value={proformaForm.reference} onChange={e=>setProformaForm({...proformaForm,reference:e.target.value})}/></div>
                  <div><label>Payment Terms</label><input value={proformaForm.payment_terms} onChange={e=>setProformaForm({...proformaForm,payment_terms:e.target.value})}/></div>
                </div>
                <h3>Line Items</h3>
                {proformaForm.lines.map((line, index) => (
                  <div className="form-grid" key={index} style={{borderBottom:"1px solid #eee",paddingBottom:12,marginBottom:12}}>
                    <div><label>Description *</label><input required value={line.description} onChange={e=>setProformaForm({...proformaForm,lines:proformaForm.lines.map((x,i)=>i===index?{...x,description:e.target.value}:x)})}/></div>
                    <div><label>Quantity *</label><input type="number" min="0.001" step="0.001" required value={line.quantity} onChange={e=>setProformaForm({...proformaForm,lines:proformaForm.lines.map((x,i)=>i===index?{...x,quantity:e.target.value}:x)})}/></div>
                    <div><label>Unit Price *</label><input type="number" min="0" step="0.01" required value={line.unit_price} onChange={e=>setProformaForm({...proformaForm,lines:proformaForm.lines.map((x,i)=>i===index?{...x,unit_price:e.target.value}:x)})}/></div>
                    <div><label>Discount Amount</label><input type="number" min="0" step="0.01" value={line.discount_amount} onChange={e=>setProformaForm({...proformaForm,lines:proformaForm.lines.map((x,i)=>i===index?{...x,discount_amount:e.target.value}:x)})}/></div>
                    <div><label>Estimated Tax Rate (%)</label><input type="number" min="0" max="100" step="0.001" value={line.tax_rate} onChange={e=>setProformaForm({...proformaForm,lines:proformaForm.lines.map((x,i)=>i===index?{...x,tax_rate:e.target.value}:x)})}/></div>
                    {proformaForm.lines.length > 1 && <div><label>&nbsp;</label><button type="button" onClick={()=>setProformaForm({...proformaForm,lines:proformaForm.lines.filter((_,i)=>i!==index)})}>Remove line</button></div>}
                  </div>
                ))}
                <div className="bill-actions">
                  <button type="button" onClick={()=>setProformaForm({...proformaForm,lines:[...proformaForm.lines,{description:"",quantity:"1",unit_price:"0",discount_amount:"0",tax_rate:"0"}]})}>+ Add Line</button>
                  <button type="submit" disabled={loading || clients.length===0}>{loading ? "Saving..." : "Save Proforma Invoice"}</button>
                </div>
                <label>Notes / Declaration</label><textarea rows="2" value={proformaForm.notes} onChange={e=>setProformaForm({...proformaForm,notes:e.target.value})}/>
                {clients.length===0 && <p className="error-message">Create a client in Client Management before creating a proforma invoice.</p>}
              </form>
            )}
            <table>
              <thead><tr><th>Proforma Number</th><th>Client</th><th>Issue Date</th><th>Valid Until</th><th>Total</th><th>Status</th><th>Action</th></tr></thead>
              <tbody>
                {proformas.map(p => <tr key={p.id}><td>{p.invoice_number}</td><td>{p.client_name}</td><td>{p.issue_date}</td><td>{p.valid_until || "-"}</td><td>{p.currency} {Number(p.total_amount).toLocaleString("en-IN",{minimumFractionDigits:2,maximumFractionDigits:2})}</td><td>{p.status}</td><td>
                  {p.status==="DRAFT" && <button type="button" onClick={async()=>{const actor=window.prompt("Your name (submitter):","Accountant");if(!actor)return;try{await updateProformaStatus(p.id,"PENDING_APPROVAL",actor);setSuccess("Proforma submitted for approval.");await loadData();}catch(err){setError(err.message||"Could not submit proforma.");}}}>Send for Approval</button>}
                  {p.status==="PENDING_APPROVAL" && <div className="bill-actions">
                    <button type="button" onClick={async()=>{const actor=window.prompt("Approver name:","Finance Approver");if(!actor)return;try{await updateProformaStatus(p.id,"APPROVED",actor);setSuccess("Proforma approved.");await loadData();}catch(err){setError(err.message||"Could not approve proforma.");}}}>Approve</button>
                    <button type="button" onClick={async()=>{const actor=window.prompt("Approver name:","Finance Approver");if(!actor)return;const reason=window.prompt("Reason for rejection (required):");if(!reason||!reason.trim())return;try{await updateProformaStatus(p.id,"REJECTED",actor,reason);setSuccess("Proforma rejected.");await loadData();}catch(err){setError(err.message||"Could not reject proforma.");}}}>Reject</button>
                  </div>}
                  {p.status==="APPROVED" && <button type="button" onClick={async()=>{const actor=window.prompt("Issued by:","Accounts Team");if(!actor)return;try{await updateProformaStatus(p.id,"ISSUED",actor);setSuccess("Proforma marked as issued.");await loadData();}catch(err){setError(err.message||"Could not issue proforma.");}}}>Mark as Issued</button>}
                  {(p.status==="APPROVED" || p.status==="ISSUED") && <button type="button" onClick={()=>window.open(getProformaPdfUrl(p.id), "_blank", "noopener,noreferrer")}>Preview / Download PDF</button>}
                  {p.status==="REJECTED" && <button type="button" onClick={async()=>{const actor=window.prompt("Your name (resubmitter):","Accountant");if(!actor)return;try{await updateProformaStatus(p.id,"PENDING_APPROVAL",actor);setSuccess("Proforma resubmitted for approval.");await loadData();}catch(err){setError(err.message||"Could not resubmit proforma.");}}}>Resubmit</button>}
                  {p.status==="REJECTED" && <small>Reason: {p.rejection_reason || "Not provided"}</small>}
                  {p.status==="APPROVED" && p.approved_by && <small>Approved by {p.approved_by}</small>}
                  {p.status==="ISSUED" && p.issued_by && <small>Issued by {p.issued_by}</small>}
                </td></tr>)}
                {proformas.length===0 && <tr><td colSpan="7">No proforma invoices created yet.</td></tr>}
              </tbody>
            </table>
            <p className="muted">Proforma invoices are estimates, not final tax invoices. Approved proformas can be previewed or downloaded as PDF. PDFs are unavailable before approval.</p>
          </section>
        )}

        {activePage === "clients" && (
          <section className="table-card client-section">
            <div className="section-header">
              <div><h2>Clients</h2><p>Create and maintain your client records</p></div>
              <button type="button" onClick={() => { setEditingClientId(null); setClientForm({ client_code:"", legal_name:"", trade_name:"", country:"India", billing_email:"", billing_phone:"", accounts_email:"", gstin:"", pan:"", billing_address:"", service_address:"", currency:"INR", invoice_frequency:"Monthly", payment_terms_days:30 }); setShowClientForm(!showClientForm); }}>{showClientForm ? "Close Form" : "+ Add Client"}</button>
            </div>
            {showClientForm && (
              <form className="form-card" onSubmit={async (e) => {
              e.preventDefault(); setLoading(true); setError(""); setSuccess("");
              try {
                const payload = { ...clientForm, billing_email: clientForm.billing_email || null, accounts_email: clientForm.accounts_email || null, credit_limit: null };
                if (editingClientId) await updateClient(editingClientId, payload); else await createClient(payload);
                setSuccess(editingClientId ? "Client updated." : "Client created.");
                setEditingClientId(null); setShowClientForm(false); await loadData();
              } catch (err) { setError(err.message || "Could not save client."); } finally { setLoading(false); }
            }}>
              <div className="form-grid">
                <div><label>Client Code *</label><input value={clientForm.client_code} disabled={Boolean(editingClientId)} required onChange={e=>setClientForm({...clientForm,client_code:e.target.value})}/></div>
                <div><label>Legal Name *</label><input value={clientForm.legal_name} required onChange={e=>setClientForm({...clientForm,legal_name:e.target.value})}/></div>
                <div><label>Trade Name</label><input value={clientForm.trade_name} onChange={e=>setClientForm({...clientForm,trade_name:e.target.value})}/></div>
                <div><label>Country</label><input value={clientForm.country} onChange={e=>setClientForm({...clientForm,country:e.target.value})}/></div>
                <div><label>Billing Email</label><input type="email" value={clientForm.billing_email} onChange={e=>setClientForm({...clientForm,billing_email:e.target.value})}/></div>
                <div><label>Billing Phone</label><input value={clientForm.billing_phone} onChange={e=>setClientForm({...clientForm,billing_phone:e.target.value})}/></div>
                <div><label>Accounts Email</label><input type="email" value={clientForm.accounts_email} onChange={e=>setClientForm({...clientForm,accounts_email:e.target.value})}/></div>
                <div><label>GSTIN</label><input value={clientForm.gstin} onChange={e=>setClientForm({...clientForm,gstin:e.target.value.toUpperCase()})}/></div>
                <div><label>PAN</label><input value={clientForm.pan} onChange={e=>setClientForm({...clientForm,pan:e.target.value.toUpperCase()})}/></div>
                <div><label>Currency</label><input maxLength="3" value={clientForm.currency} onChange={e=>setClientForm({...clientForm,currency:e.target.value.toUpperCase()})}/></div>
                <div><label>Invoice Frequency</label><select value={clientForm.invoice_frequency} onChange={e=>setClientForm({...clientForm,invoice_frequency:e.target.value})}><option>Monthly</option><option>Weekly</option><option>Quarterly</option><option>Annually</option><option>Milestone</option></select></div>
                <div><label>Payment Terms (days)</label><input type="number" min="0" value={clientForm.payment_terms_days} onChange={e=>setClientForm({...clientForm,payment_terms_days:Number(e.target.value)})}/></div>
              </div>
              <div className="client-address-grid">
                <div><label>Billing Address</label><textarea rows="3" value={clientForm.billing_address} onChange={e=>setClientForm({...clientForm,billing_address:e.target.value})}/></div>
                <div><label>Service Address</label><textarea rows="3" value={clientForm.service_address} onChange={e=>setClientForm({...clientForm,service_address:e.target.value})}/></div>
              </div>
              <div className="bill-actions"><button disabled={loading} type="submit">{loading ? "Saving..." : editingClientId ? "Update Client" : "Create Client"}</button><button type="button" onClick={()=>{setEditingClientId(null);setShowClientForm(false);}}>Cancel</button></div>
              </form>
            )}
            <div className="section-header"><h2>Client List</h2><span>{clients.length} clients</span></div>
            <table>
              <thead><tr><th>Client Code</th><th>Client Name</th><th>Country</th><th>Billing Email</th><th>GSTIN</th><th>Action</th></tr></thead>
              <tbody>
                {clients.map((client) => (
                  <tr key={client.id}>
                    <td>{client.client_code}</td>
                    <td>{client.legal_name}</td>
                    <td>{client.country}</td>
                    <td>{client.billing_profile?.billing_email || "-"}</td>
                    <td>{client.tax_profile?.gstin || "-"}</td>
                    <td><button type="button" onClick={() => {
                      setEditingClientId(client.id);
                      setShowClientForm(true);
                      setClientForm({...client,...client.billing_profile,...client.tax_profile,...client.credit_terms,client_code:client.client_code,legal_name:client.legal_name,country:client.country});
                      window.scrollTo({top:0,behavior:"smooth"});
                    }}>Edit</button></td>
                  </tr>
                ))}
                {clients.length === 0 && <tr><td colSpan="6">No clients created yet.</td></tr>}
              </tbody>
            </table>
          </section>
        )}
      </main>
    </div>
  );
}

export default App;
