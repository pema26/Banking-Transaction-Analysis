let activeRequest;
let displayedSearch = window.location.search;

async function loadDashboard(url, addToHistory) {
    // Cancel an older request so its response cannot replace newer results.
    if (activeRequest) activeRequest.abort();
    const request = new AbortController();
    activeRequest = request;

    try {
        const response = await fetch(url, { signal: request.signal });
        if (!response.ok) throw new Error("Could not load dashboard");

        // Since flask already renders the html, pick out the updated dashboard.
        const page = new DOMParser().parseFromString(await response.text(), "text/html");
        const dashboard = page.querySelector("#dashboard");
        if (!dashboard) throw new Error("Dashboard is missing");
        if (request.signal.aborted) return;

        const focusApply = addToHistory && document.activeElement.matches(".filters button");
        document.querySelector("#dashboard").replaceWith(dashboard);
        if (focusApply) dashboard.querySelector(".filters button")?.focus({ preventScroll: true });

        if (addToHistory && url.href !== window.location.href) history.pushState(null, "", url);
        displayedSearch = url.search;
    } catch {
        if (request.signal.aborted) return;
        if (addToHistory) window.location.assign(url);
        else window.location.reload();
    }
}

// Listen on the document so the replacement form works too.
document.addEventListener("submit", (event) => {
    const form = event.target;
    if (!form.matches(".filters")) return;

    event.preventDefault();
    const url = new URL(form.action);
    url.search = new URLSearchParams(new FormData(form));
    loadDashboard(url, true);
});

window.addEventListener("popstate", () => {
    // Forward can return to the view already on screen while Back is loading.
    if (window.location.search === displayedSearch) {
        if (activeRequest) activeRequest.abort();
        return;
    }

    loadDashboard(new URL(window.location.href), false);
});
