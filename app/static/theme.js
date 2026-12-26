// Dark unless the person has chosen light. Runs before paint to avoid a flash.
try { document.documentElement.dataset.theme = localStorage.getItem("theme") || "dark"; }
catch { document.documentElement.dataset.theme = "dark"; }
