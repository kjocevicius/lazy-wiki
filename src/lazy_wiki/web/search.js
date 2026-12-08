// Keep an unfinished query through automatic page refreshes.
const searchForm = document.getElementById("search"), searchInput = document.getElementById("search-q");
const searchKey = "lazy-wiki-search:" + location.pathname;
searchInput.value = sessionStorage.getItem(searchKey) || "";
searchInput.addEventListener("input", () => sessionStorage.setItem(searchKey, searchInput.value));
searchForm.addEventListener("submit", () => sessionStorage.removeItem(searchKey));
