const API_BASE_URL = '';

// 设备指纹：基于 canvas + 屏幕 + UA 等硬件特征，清缓存后不变
function generateDeviceFingerprint() {
    const components = [];
    
    // 1. Canvas 指纹
    try {
        const canvas = document.createElement('canvas');
        canvas.width = 200;
        canvas.height = 50;
        const ctx = canvas.getContext('2d');
        ctx.textBaseline = 'top';
        ctx.font = '14px Arial';
        ctx.fillStyle = '#f60';
        ctx.fillRect(0, 0, 100, 30);
        ctx.fillStyle = '#069';
        ctx.fillText('SlideCart FP', 2, 15);
        ctx.fillStyle = 'rgba(102, 204, 0, 0.7)';
        ctx.fillText('SlideCart FP', 4, 17);
        components.push(canvas.toDataURL());
    } catch (e) {
        components.push('canvas-unsupported');
    }
    
    // 2. 屏幕分辨率 + 色深
    components.push(`${screen.width}x${screen.height}x${screen.colorDepth}`);
    
    // 3. User Agent
    components.push(navigator.userAgent);
    
    // 4. 时区
    components.push(Intl.DateTimeFormat().resolvedOptions().timeZone);
    
    // 5. 硬件并发数
    components.push(navigator.hardwareConcurrency || 'unknown');
    
    // 6. 平台
    components.push(navigator.platform || 'unknown');
    
    // 简单哈希
    const raw = components.join('|||');
    let hash = 0;
    for (let i = 0; i < raw.length; i++) {
        const char = raw.charCodeAt(i);
        hash = ((hash << 5) - hash) + char;
        hash = hash & hash; // Convert to 32-bit integer
    }
    return 'fp_' + Math.abs(hash).toString(36);
}

const deviceFingerprint = generateDeviceFingerprint();

// DOM Elements
const searchForm = document.getElementById('search-form');
const searchInput = document.getElementById('search-input');
const resultsGrid = document.getElementById('results-grid');
const resultsHeader = document.getElementById('results-header');
const resultsStats = document.getElementById('results-stats');
const initialState = document.getElementById('initial-state');
const loadingState = document.getElementById('loading-state');
const pagination = document.getElementById('pagination');
const btnPrevPage = document.getElementById('btn-prev-page');
const btnNextPage = document.getElementById('btn-next-page');
const pageInfo = document.getElementById('page-info');

const mainResultsArea = document.getElementById('main-results-area');
const previewArea = document.getElementById('preview-area');
const btnClosePreview = document.getElementById('btn-close-preview');
const previewTitle = document.getElementById('preview-title');
const previewPage = document.getElementById('preview-page');
const previewImage = document.getElementById('preview-image');

const cartItemsContainer = document.getElementById('cart-items');
const cartCount = document.getElementById('cart-count');
const emptyCartState = document.getElementById('empty-cart-state');
const btnClearCart = document.getElementById('btn-clear-cart');
const btnExport = document.getElementById('btn-export');
const toastContainer = document.getElementById('toast-container');

// State
let currentPage = 1;
let currentQuery = '';
const limit = 20;
let totalResults = 0;
let currentResults = [];
let cart = JSON.parse(localStorage.getItem('slideCart')) || [];
let authToken = localStorage.getItem('slideAuthToken') || '';
let userPhone = localStorage.getItem('slideUserPhone') || '';

// Auth Elements
const loginModal = document.getElementById('login-modal');
const loginForm = document.getElementById('login-form');
const loginPhone = document.getElementById('login-phone');
const loginCode = document.getElementById('login-code');
const btnGetCode = document.getElementById('btn-get-code');

// Initialization
function init() {
    checkAuth();
    renderCart();
    
    if (btnClosePreview) {
        btnClosePreview.addEventListener('click', (e) => {
            e.stopPropagation();
            previewArea.style.display = 'none';
            mainResultsArea.style.display = 'flex';
        });
    }
    
    if (previewArea) {
        previewArea.addEventListener('click', () => {
            previewArea.style.display = 'none';
            mainResultsArea.style.display = 'flex';
        });
    }
    
    // Auth Listeners
    btnGetCode.addEventListener('click', async () => {
        const phone = loginPhone.value.trim();
        if (!/^1[3-9]\d{9}$/.test(phone)) {
            showToast('请输入正确的11位手机号', 'error');
            return;
        }
        
        try {
            const res = await fetch(`${API_BASE_URL}/api/auth/request-code`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ phone })
            });
            const data = await res.json();
            if (res.ok) {
                showToast(data.message, 'success');
                btnGetCode.disabled = true;
                let countdown = 60;
                const timer = setInterval(() => {
                    btnGetCode.textContent = `${countdown}s后重发`;
                    countdown--;
                    if (countdown < 0) {
                        clearInterval(timer);
                        btnGetCode.disabled = false;
                        btnGetCode.textContent = '获取验证码';
                    }
                }, 1000);
            } else {
                showToast(data.detail, 'error');
            }
        } catch (e) {
            showToast('网络错误', 'error');
        }
    });

    loginForm.addEventListener('submit', async (e) => {
        e.preventDefault();
        const phone = loginPhone.value.trim();
        const code = loginCode.value.trim();
        
        try {
            const res = await fetch(`${API_BASE_URL}/api/auth/login`, {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'X-Token': authToken,
                    'X-Device-Fingerprint': deviceFingerprint
                },
                body: JSON.stringify({ phone, code })
            });
            const data = await res.json();
            if (res.ok) {
                authToken = data.token;
                userPhone = data.phone;
                localStorage.setItem('slideAuthToken', authToken);
                localStorage.setItem('slideUserPhone', userPhone);
                showToast(data.message, 'success');
                loginModal.classList.remove('active');
            } else {
                showToast(data.detail, 'error');
            }
        } catch (e) {
            showToast('登录请求失败', 'error');
        }
    });

    searchForm.addEventListener('submit', async (e) => {
        e.preventDefault();
        if (!checkAuth()) return;
        const query = searchInput.value.trim();
        if (!query) return;
        
        currentQuery = query;
        currentPage = 1;
        await performSearch();
    });

    // Removed duplicate previewArea listener, already handled in init

    btnPrevPage.addEventListener('click', () => {
        if (currentPage > 1) {
            currentPage--;
            performSearch();
        }
    });

    btnNextPage.addEventListener('click', () => {
        const totalPages = Math.ceil(totalResults / limit);
        if (currentPage < totalPages) {
            currentPage++;
            performSearch();
        }
    });

    btnClearCart.addEventListener('click', () => {
        if (confirm('确定要清空购物车吗？')) {
            cart = [];
            saveCart();
            renderCart();
            showToast('购物车已清空', 'success');
        }
    });

    // 管理按钮事件
    const btnAdmin = document.getElementById('btn-admin');
    if (btnAdmin) {
        btnAdmin.addEventListener('click', openAdminModal);
    }
    const btnAdminAction = document.getElementById('btn-admin-action');
    if (btnAdminAction) {
        btnAdminAction.addEventListener('click', performAdminAction);
    }

    btnExport.addEventListener('click', async () => {
        if (cart.length === 0) return;
        if (!checkAuth()) return;
        
        const slideIds = cart.map(item => item.slide_id);
        
        btnExport.disabled = true;
        const originalHtml = btnExport.innerHTML;
        btnExport.innerHTML = '<i class="ri-loader-4-line spin"></i> 导出中...';
        
        try {
            const res = await fetch(`${API_BASE_URL}/api/export`, {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'X-Token': authToken
                },
                body: JSON.stringify({ slide_ids: slideIds })
            });
            
            if (res.status === 401 || res.status === 403) {
                handleAuthError();
                return;
            }
            
            if (res.ok) {
                const data = await res.json();
                if (data.download_url) {
                    window.location.href = API_BASE_URL + data.download_url;
                    showToast('合并成功，正在下载...', 'success');
                } else {
                    showToast(data.message, 'success');
                }
            } else {
                const data = await res.json();
                showToast(data.detail || '合并失败', 'error');
            }
        } catch (e) {
            showToast('导出请求发送失败', 'error');
        } finally {
            btnExport.disabled = cart.length === 0;
            btnExport.innerHTML = originalHtml;
        }
    });

    // Sidebar resize logic
    const sidebar = document.querySelector('.cart-sidebar');
    const resizeHandle = document.querySelector('.resize-handle');
    let isResizing = false;

    if (sidebar && resizeHandle) {
        resizeHandle.addEventListener('mousedown', (e) => {
            isResizing = true;
            document.body.style.cursor = 'col-resize';
            resizeHandle.classList.add('active');
            e.preventDefault();
        });

        document.addEventListener('mousemove', (e) => {
            if (!isResizing) return;
            let newWidth = e.clientX - sidebar.getBoundingClientRect().left;
            if (newWidth < 300) newWidth = 300;
            if (newWidth > 800) newWidth = 800;
            sidebar.style.width = `${newWidth}px`;
        });

        document.addEventListener('mouseup', () => {
            if (isResizing) {
                isResizing = false;
                document.body.style.cursor = '';
                resizeHandle.classList.remove('active');
            }
        });
    }
}

function checkAuth() {
    if (!authToken) {
        loginModal.classList.add('active');
        return false;
    }
    return true;
}

function handleAuthError() {
    showToast('登录凭证无效或在其他设备登录，请重新验证', 'error');
    authToken = '';
    localStorage.removeItem('slideAuthToken');
    loginModal.classList.add('active');
}

// Search Logic
async function performSearch() {
    showLoading();
    
    try {
        const response = await fetch(`${API_BASE_URL}/api/search?q=${encodeURIComponent(currentQuery)}&page=${currentPage}&limit=${limit}`, {
            headers: {
                'X-Token': authToken
            }
        });
        
        if (response.status === 401 || response.status === 403) {
            hideLoading();
            handleAuthError();
            return;
        }
        
        if (!response.ok) throw new Error('网络请求失败');
        
        const data = await response.json();
        totalResults = data.total;
        currentResults = data.results;
        
        renderResults(data.results);
        updatePagination();
    } catch (error) {
        console.error('Search error:', error);
        showToast('搜索失败，请检查服务是否运行', 'error');
        hideLoading();
    }
}

function showLoading() {
    previewArea.style.display = 'none';
    mainResultsArea.style.display = 'flex';
    initialState.style.display = 'none';
    resultsGrid.innerHTML = '';
    resultsHeader.style.display = 'none';
    pagination.style.display = 'none';
    loadingState.style.display = 'flex';
}

function hideLoading() {
    loadingState.style.display = 'none';
}

// Render Results
function renderResults(results) {
    hideLoading();
    resultsHeader.style.display = 'flex';
    resultsStats.textContent = `找到 ${totalResults} 张相关幻灯片`;
    
    if (results.length === 0) {
        resultsGrid.innerHTML = `
            <div class="col-span-full text-center py-12 text-muted">
                <i class="ri-file-search-line" style="font-size: 3rem; margin-bottom: 1rem; display: block;"></i>
                <p>没有找到匹配的幻灯片</p>
            </div>
        `;
        return;
    }

    resultsGrid.innerHTML = results.map(slide => {
        // Highlight search keyword in snippet
        let highlightedSnippet = slide.text_snippet;
        const keywords = currentQuery.split(/\s+/);
        if (keywords.length > 1) {
            keywords.forEach(kw => {
                if (kw.trim()) {
                    const regex = new RegExp(`(${kw.trim()})`, 'gi');
                    highlightedSnippet = highlightedSnippet.replace(regex, '<em>$1</em>');
                }
            });
        } else {
            const parts = currentQuery.match(/[a-zA-Z0-9]+|[^a-zA-Z0-9\s]+/g) || [currentQuery];
            parts.forEach(kw => {
                if (kw.trim()) {
                    const regex = new RegExp(`(${kw.trim()})`, 'gi');
                    highlightedSnippet = highlightedSnippet.replace(regex, '<em>$1</em>');
                }
            });
        }
        
        // Thumbnail URL fallback
        const thumbUrl = slide.thumbnail_url 
            ? `${API_BASE_URL}${slide.thumbnail_url}` 
            : '';

        const isInCart = cart.some(item => item.slide_id === slide.slide_id);

        let actionButtonHtml = '';
        if (slide.duplicate_count > 1) {
            actionButtonHtml = `
                <button class="btn-add-cart" onclick="openSourcesModal(${slide.slide_id}, '${thumbUrl}')">
                    <i class="ri-folder-open-line"></i> 
                    选择来源 (${slide.duplicate_count})
                </button>
                <button class="btn-add-cart btn-add-all" style="margin-top: 8px; background: rgba(59, 130, 246, 0.9);" onclick="addAllFromPresentation(${slide.presentation_id})">
                    <i class="ri-stack-line"></i> 
                    选取全篇
                </button>
            `;
        } else {
            actionButtonHtml = `
                <button class="btn-add-cart" onclick="toggleCartItem(${slide.slide_id}, '${slide.filename.replace(/'/g, "\\'")}', ${slide.slide_index}, '${thumbUrl}')">
                    <i class="ri-${isInCart ? 'check-line' : 'add-line'}"></i> 
                    ${isInCart ? '已添加' : '加入拼装'}
                </button>
                <button class="btn-add-cart btn-add-all" style="margin-top: 8px; background: rgba(59, 130, 246, 0.9);" onclick="addAllFromPresentation(${slide.presentation_id})">
                    <i class="ri-stack-line"></i> 
                    选取全篇
                </button>
            `;
        }

        return `
            <div class="slide-card">
                <div class="card-thumb-wrapper">
                    ${thumbUrl 
                        ? `<img src="${thumbUrl}" alt="Slide ${slide.slide_index}" class="card-thumb" onclick="previewSearchResult('${slide.filename.replace(/'/g, "\\'")}', ${slide.slide_index}, '${thumbUrl}')" style="cursor: pointer;" onerror="this.outerHTML='<div class=\\'card-thumb placeholder\\' style=\\'display:flex;align-items:center;justify-content:center;background:#1a1d29;color:#ef4444;width:100%;height:100%;\\'>Image Error</div>'">`
                        : `<div class="card-thumb placeholder" onclick="previewSearchResult('${slide.filename.replace(/'/g, "\\'")}', ${slide.slide_index}, '${thumbUrl}')" style="cursor: pointer; display:flex;align-items:center;justify-content:center;background:#1a1d29;color:#475569;width:100%;height:100%;">No Preview</div>`
                    }
                    <span class="card-page-badge">P${slide.slide_index}</span>
                    <div class="card-overlay">
                        ${actionButtonHtml}
                    </div>
                </div>
                <div class="card-content">
                    <div class="card-filename" title="${slide.filename}" onclick="previewSearchResult('${slide.filename.replace(/'/g, "\\'")}', ${slide.slide_index}, '${thumbUrl}')" style="cursor: pointer;">
                        <i class="ri-file-ppt-2-fill"></i> ${slide.filename}
                    </div>
                    <div class="card-snippet">${highlightedSnippet}</div>
                </div>
            </div>
        `;
    }).join('');
}

window.openSourcesModal = function(slideId, thumbUrl) {
    const slide = currentResults.find(s => s.slide_id === slideId);
    if (!slide) return;
    
    const listContainer = document.getElementById('sources-list');
    listContainer.innerHTML = slide.sources.map(src => {
        const isInCart = cart.some(item => item.slide_id === src.slide_id);
        const btnClass = isInCart ? 'btn-ghost text-success' : 'btn-primary outline';
        const btnText = isInCart ? '<i class="ri-check-line"></i> 已添加' : '<i class="ri-add-line"></i> 加入拼装';
        
        const deleteBtnHtml = isAdmin ? `<button class="btn-primary" style="font-size: 13px; padding: 6px 12px; white-space: nowrap; flex-shrink: 0; background: var(--danger, #ef4444); border-color: transparent;" onclick="deleteSource(${src.presentation_id}, ${slideId});" title="删除并从系统中下架该文档"><i class="ri-delete-bin-line"></i> 删除</button>` : '';
        
        return `
            <div class="source-item" style="display: flex; justify-content: space-between; align-items: center; padding: 12px; border-bottom: 1px solid var(--border-color);">
                <div class="source-info" style="overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 60%;">
                    <div style="font-weight: 500; font-size: 14px;" title="${src.filename}"><i class="ri-file-ppt-2-line text-muted"></i> ${src.filename}</div>
                    <div style="font-size: 12px; color: var(--text-muted); margin-top: 4px;">第 ${src.slide_index} 页</div>
                </div>
                <div style="display: flex; gap: 8px;">
                    <button class="${btnClass}" style="font-size: 13px; padding: 6px 12px; white-space: nowrap; flex-shrink: 0;" onclick="toggleCartItem(${src.slide_id}, '${src.filename.replace(/'/g, "\\'")}', ${src.slide_index}, '${thumbUrl}'); closeSourcesModal();">
                        ${btnText}
                    </button>
                    <button class="btn-primary" style="font-size: 13px; padding: 6px 12px; white-space: nowrap; flex-shrink: 0; background: rgba(59, 130, 246, 0.9);" onclick="addAllFromPresentation(${src.presentation_id}); closeSourcesModal();">
                        <i class="ri-stack-line"></i> 全篇
                    </button>
                    ${deleteBtnHtml}
                </div>
            </div>
        `;
    }).join('');
    
    document.getElementById('sources-modal').classList.add('active');
}

window.closeSourcesModal = function() {
    document.getElementById('sources-modal').classList.remove('active');
}

window.deleteSource = async function(presentationId, slideId) {
    if (!confirm('确定要删除该来源并从系统中下架吗？\n（原始PPT文件不会被删除）')) return;
    try {
        const res = await fetch(`${API_BASE_URL}/api/admin/unpublish`, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-Token': authToken
            },
            body: JSON.stringify({ presentation_ids: [presentationId] })
        });
        if (res.ok) {
            showToast('删除来源成功', 'success');
            const slide = currentResults.find(s => s.slide_id === slideId);
            if (slide) {
                slide.sources = slide.sources.filter(src => src.presentation_id !== presentationId);
                slide.duplicate_count = slide.sources.length;
            }
            if (slide && slide.sources.length > 0) {
                const thumbUrl = slide.thumbnail_url ? `${API_BASE_URL}${slide.thumbnail_url}` : '';
                openSourcesModal(slideId, thumbUrl);
            } else {
                closeSourcesModal();
                performSearch();
            }
        } else {
            showToast('删除失败', 'error');
        }
    } catch (e) {
        showToast('请求失败', 'error');
    }
}

function updatePagination() {
    const totalPages = Math.ceil(totalResults / limit);
    if (totalPages <= 1) {
        pagination.style.display = 'none';
        return;
    }
    
    pagination.style.display = 'flex';
    pageInfo.textContent = `${currentPage} / ${totalPages}`;
    btnPrevPage.disabled = currentPage === 1;
    btnNextPage.disabled = currentPage === totalPages;
}

// Cart Logic
let activeInsertIndex = null;

window.setInsertIndex = function(index) {
    if (activeInsertIndex === index) {
        activeInsertIndex = null;
    } else {
        activeInsertIndex = index;
    }
    renderCart();
}

window.toggleCartItem = function(slideId, filename, slideIndex, thumbUrl) {
    const existingIndex = cart.findIndex(item => item.slide_id === slideId);
    
    if (existingIndex >= 0) {
        // Remove
        cart.splice(existingIndex, 1);
        if (activeInsertIndex !== null && activeInsertIndex > existingIndex) {
            activeInsertIndex--;
        }
        showToast(`已从购物车移除`, 'success');
    } else {
        // Add
        const newItem = {
            slide_id: slideId,
            filename: filename,
            slide_index: slideIndex,
            thumbnail_url: thumbUrl
        };
        if (activeInsertIndex !== null) {
            cart.splice(activeInsertIndex, 0, newItem);
            activeInsertIndex++;
        } else {
            cart.push(newItem);
        }
        showToast(`已添加到购物车`, 'success');
    }
    
    saveCart();
    renderCart();
    // Re-render current results to update button states if we are on search page
    if (resultsGrid.innerHTML !== '') {
        // Just a quick hack to update button UI without re-fetching
        const btns = document.querySelectorAll('.btn-add-cart');
        // Real app would bind this better, but this works for vanilla JS
        performSearch(); // Re-fetch to keep it simple and in sync
    }
}

window.removeCartItem = function(slideId) {
    cart = cart.filter(item => item.slide_id !== slideId);
    saveCart();
    renderCart();
    if (resultsGrid.innerHTML !== '') performSearch();
}

window.addAllFromPresentation = async function(presentationId) {
    if (!checkAuth()) return;
    
    // show loading on the button perhaps? just toast for now
    showToast('正在获取全篇幻灯片...', 'success');
    
    try {
        const res = await fetch(`${API_BASE_URL}/api/presentation/${presentationId}/slides`, {
            headers: {
                'X-Token': authToken
            }
        });
        
        if (res.status === 401 || res.status === 403) {
            handleAuthError();
            return;
        }
        
        if (!res.ok) throw new Error('网络请求失败');
        
        const data = await res.json();
        const slides = data.slides;
        
        let addedCount = 0;
        let insertPos = activeInsertIndex !== null ? activeInsertIndex : cart.length;
        slides.forEach(slide => {
            const exists = cart.some(item => item.slide_id === slide.slide_id);
            if (!exists) {
                cart.splice(insertPos, 0, {
                    slide_id: slide.slide_id,
                    filename: slide.filename,
                    slide_index: slide.slide_index,
                    thumbnail_url: slide.thumbnail_url ? `${API_BASE_URL}${slide.thumbnail_url}` : ''
                });
                insertPos++;
                addedCount++;
            }
        });
        if (activeInsertIndex !== null) {
            activeInsertIndex = insertPos;
        }
        
        saveCart();
        renderCart();
        if (resultsGrid.innerHTML !== '') performSearch();
        
        if (addedCount > 0) {
            showToast(`成功添加 ${addedCount} 张幻灯片`, 'success');
        } else {
            showToast(`全篇幻灯片已在购物车中`, 'success');
        }
        
    } catch (e) {
        console.error(e);
        showToast('获取全篇失败', 'error');
    }
}

function saveCart() {
    localStorage.setItem('slideCart', JSON.stringify(cart));
}

let cartSortable = null;

function renderCart() {
    cartCount.textContent = cart.length;
    btnExport.disabled = cart.length === 0;
    const cartItemsList = document.getElementById('cart-items-list');
    
    if (cart.length === 0) {
        cartItemsList.innerHTML = '';
        emptyCartState.style.display = 'flex';
        return;
    }
    
    emptyCartState.style.display = 'none';
    
    const itemsHtml = cart.map((item, index) => `
        <div class="cart-insert-gap ${activeInsertIndex === index ? 'active' : ''}" onclick="setInsertIndex(${index})">
            <div class="gap-line"></div>
        </div>
        <div class="cart-item" data-index="${index}" style="cursor: grab;">
            ${(item.thumbnail_url && !item.thumbnail_url.startsWith('data:image'))
                ? `<img src="${item.thumbnail_url}" alt="thumb" class="cart-item-thumb" onerror="this.outerHTML='<div class=\\'cart-item-thumb placeholder\\' style=\\'display:flex;align-items:center;justify-content:center;background:#1a1d29;color:#ef4444;width:80px;height:45px;border-radius:4px;font-size:10px;flex-shrink:0;\\'>Error</div>'">`
                : `<div class="cart-item-thumb placeholder" style="display:flex;align-items:center;justify-content:center;background:#1a1d29;color:#475569;width:80px;height:45px;border-radius:4px;font-size:10px;flex-shrink:0;">No Prev</div>`
            }
            <div class="cart-item-info" style="cursor: pointer;" onclick="previewCartItem(${index})">
                <div class="cart-item-filename" title="${item.filename}">${item.filename}</div>
                <div class="cart-item-page">Page ${item.slide_index}</div>
            </div>
            <button class="btn-remove-item" onclick="removeCartItem(${item.slide_id})" title="移除">
                <i class="ri-close-line"></i>
            </button>
        </div>
    `).join('');
    
    const finalGapHtml = cart.length > 0 ? `
        <div class="cart-insert-gap ${activeInsertIndex === cart.length ? 'active' : ''}" onclick="setInsertIndex(${cart.length})">
            <div class="gap-line"></div>
        </div>
    ` : '';
    
    cartItemsList.innerHTML = itemsHtml + finalGapHtml;
    
    if (cartSortable) {
        cartSortable.destroy();
    }
    
    cartSortable = new Sortable(cartItemsList, {
        animation: 150,
        draggable: '.cart-item',
        ghostClass: 'sortable-ghost',
        onEnd: function (evt) {
            if (evt.oldDraggableIndex === evt.newDraggableIndex) return;
            const item = cart.splice(evt.oldDraggableIndex, 1)[0];
            cart.splice(evt.newDraggableIndex, 0, item);
            if (activeInsertIndex !== null) activeInsertIndex = null;
            saveCart();
            renderCart();
        }
    });
}

// Preview and Drag & Drop Logic
window.previewCartItem = function(index) {
    const item = cart[index];
    if (!item) return;
    
    mainResultsArea.style.display = 'none';
    previewArea.style.display = 'flex';
    
    previewTitle.textContent = item.filename;
    previewPage.textContent = `第 ${item.slide_index} 页`;
    previewImage.src = item.thumbnail_url || '';
}

window.previewSearchResult = function(filename, slideIndex, thumbUrl) {
    mainResultsArea.style.display = 'none';
    previewArea.style.display = 'flex';
    
    previewTitle.textContent = filename;
    previewPage.textContent = `第 ${slideIndex} 页`;
    previewImage.src = thumbUrl || '';
}

// Native drag logic replaced by SortableJS

// Toast Notification
function showToast(message, type = 'success') {
    const toast = document.createElement('div');
    toast.className = `toast toast-${type}`;
    
    const icon = type === 'success' ? 'ri-checkbox-circle-fill' : 'ri-error-warning-fill';
    
    toast.innerHTML = `
        <i class="${icon} toast-icon"></i>
        <span>${message}</span>
    `;
    
    toastContainer.appendChild(toast);
    
    // Trigger animation
    setTimeout(() => toast.classList.add('show'), 10);
    
    // Remove after 3s
    setTimeout(() => {
        toast.classList.remove('show');
        setTimeout(() => toast.remove(), 300);
    }, 3000);
}

// ============ 管理面板逻辑 ============
let isAdmin = false;
let currentAdminTab = 'pending';
let adminSelectedIds = new Set();
let adminListData = [];

// 检测是否是管理员（本机访问）
async function checkAdminStatus() {
    // 客户端直接判断：如果当前页面是通过 localhost 或 127.0.0.1 访问的，就是管理员
    const hostname = window.location.hostname;
    if (hostname === 'localhost' || hostname === '127.0.0.1' || hostname === '::1') {
        isAdmin = true;
    } else {
        // 非本机访问时，尝试通过后端 API 确认（兜底）
        try {
            const res = await fetch(`${API_BASE_URL}/api/admin/check`);
            const data = await res.json();
            isAdmin = data.is_admin;
        } catch (e) {
            isAdmin = false;
        }
    }
    const btnAdmin = document.getElementById('btn-admin');
    if (btnAdmin) {
        btnAdmin.style.display = isAdmin ? 'flex' : 'none';
    }
}

window.openAdminModal = function() {
    if (!isAdmin) return;
    document.getElementById('admin-modal').classList.add('active');
    currentAdminTab = 'pending';
    loadAdminData();
}

window.closeAdminModal = function() {
    document.getElementById('admin-modal').classList.remove('active');
}

window.switchAdminTab = function(tab) {
    currentAdminTab = tab;
    document.querySelectorAll('.admin-tab').forEach(t => {
        t.classList.toggle('active', t.dataset.tab === tab);
    });
    
    // 更新操作按钮文案和图标
    const btnActionText = document.getElementById('btn-admin-action-text');
    const btnAction = document.getElementById('btn-admin-action');
    if (tab === 'pending') {
        btnActionText.textContent = '批量上架';
        btnAction.querySelector('i').className = 'ri-upload-2-line';
        btnAction.classList.remove('btn-danger');
    } else {
        btnActionText.textContent = '批量下架';
        btnAction.querySelector('i').className = 'ri-delete-bin-line';
        btnAction.classList.add('btn-danger');
    }
    
    adminSelectedIds.clear();
    document.getElementById('admin-select-all-checkbox').checked = false;
    loadAdminData();
}

async function loadAdminData() {
    const endpoint = currentAdminTab === 'pending' ? '/api/admin/pending' : '/api/admin/published';
    const adminList = document.getElementById('admin-list');
    adminList.innerHTML = '<div style="text-align:center;padding:40px;color:var(--text-muted);"><div class="spinner" style="margin:0 auto 12px;"></div>加载中...</div>';
    
    try {
        const res = await fetch(`${API_BASE_URL}${endpoint}`, {
            headers: { 'X-Token': authToken }
        });
        
        if (res.status === 401 || res.status === 403) {
            if (res.status === 401) handleAuthError();
            else showToast('管理功能仅限本机访问', 'error');
            return;
        }
        
        const data = await res.json();
        adminListData = data.presentations;
        
        // 更新 Tab 计数
        document.getElementById(`${currentAdminTab}-count`).textContent = data.total;
        
        // 同时加载另一个 Tab 的计数
        const otherTab = currentAdminTab === 'pending' ? 'published' : 'pending';
        const otherEndpoint = otherTab === 'pending' ? '/api/admin/pending' : '/api/admin/published';
        fetch(`${API_BASE_URL}${otherEndpoint}`, {
            headers: { 'X-Token': authToken }
        }).then(r => r.json()).then(d => {
            document.getElementById(`${otherTab}-count`).textContent = d.total;
        }).catch(() => {});
        
        renderAdminList();
    } catch (e) {
        adminList.innerHTML = '<div style="text-align:center;padding:40px;color:var(--danger);">加载失败</div>';
    }
}

function renderAdminList() {
    const adminList = document.getElementById('admin-list');
    
    if (adminListData.length === 0) {
        const emptyMsg = currentAdminTab === 'pending' 
            ? '没有待审核的 PPT，请先运行 indexer.py 扫描新文件' 
            : '没有已上架的 PPT';
        adminList.innerHTML = `<div style="text-align:center;padding:60px 20px;color:var(--text-muted);">
            <i class="ri-file-list-3-line" style="font-size:2.5rem;display:block;margin-bottom:12px;opacity:0.5;"></i>
            <p>${emptyMsg}</p>
        </div>`;
        return;
    }
    
    adminList.innerHTML = adminListData.map(pres => {
        const isSelected = adminSelectedIds.has(pres.id);
        const sizeStr = formatFileSize(pres.file_size);
        const dateStr = pres.modified_at ? pres.modified_at.split('T')[0] : '';
        // 提取目录路径用于显示
        const dirPath = pres.path.substring(0, pres.path.lastIndexOf('\\'));
        
        return `
            <label class="admin-list-item ${isSelected ? 'selected' : ''}">
                <input type="checkbox" ${isSelected ? 'checked' : ''} 
                    onchange="toggleAdminItem(${pres.id}, this.checked)">
                <div class="admin-item-icon">
                    <i class="ri-file-ppt-2-fill"></i>
                </div>
                <div class="admin-item-info">
                    <div class="admin-item-filename" title="${pres.filename}">${pres.filename}</div>
                    <div class="admin-item-meta">
                        <span><i class="ri-pages-line"></i> ${pres.slide_count} 页</span>
                        <span><i class="ri-hard-drive-2-line"></i> ${sizeStr}</span>
                        <span><i class="ri-calendar-line"></i> ${dateStr}</span>
                    </div>
                    <div class="admin-item-path" title="${dirPath}">${dirPath}</div>
                </div>
            </label>
        `;
    }).join('');
    
    updateAdminActionBtn();
}

function formatFileSize(bytes) {
    if (!bytes) return '0 B';
    const units = ['B', 'KB', 'MB', 'GB'];
    let i = 0;
    let size = bytes;
    while (size >= 1024 && i < units.length - 1) {
        size /= 1024;
        i++;
    }
    return size.toFixed(i === 0 ? 0 : 1) + ' ' + units[i];
}

window.toggleAdminItem = function(id, checked) {
    if (checked) {
        adminSelectedIds.add(id);
    } else {
        adminSelectedIds.delete(id);
    }
    // 更新全选 checkbox 状态
    const selectAllCb = document.getElementById('admin-select-all-checkbox');
    selectAllCb.checked = adminSelectedIds.size === adminListData.length && adminListData.length > 0;
    selectAllCb.indeterminate = adminSelectedIds.size > 0 && adminSelectedIds.size < adminListData.length;
    
    updateAdminActionBtn();
    // 更新选中项高亮
    document.querySelectorAll('.admin-list-item').forEach(el => {
        const cb = el.querySelector('input[type="checkbox"]');
        el.classList.toggle('selected', cb.checked);
    });
}

window.toggleAdminSelectAll = function() {
    const selectAllCb = document.getElementById('admin-select-all-checkbox');
    adminSelectedIds.clear();
    
    if (selectAllCb.checked) {
        adminListData.forEach(p => adminSelectedIds.add(p.id));
    }
    
    renderAdminList();
}

function updateAdminActionBtn() {
    const btn = document.getElementById('btn-admin-action');
    const count = adminSelectedIds.size;
    btn.disabled = count === 0;
    
    const actionText = document.getElementById('btn-admin-action-text');
    if (currentAdminTab === 'pending') {
        actionText.textContent = count > 0 ? `上架 (${count})` : '批量上架';
    } else {
        actionText.textContent = count > 0 ? `下架 (${count})` : '批量下架';
    }
}

async function performAdminAction() {
    if (adminSelectedIds.size === 0) return;
    if (!checkAuth()) return;
    
    const ids = Array.from(adminSelectedIds);
    const isPending = currentAdminTab === 'pending';
    const endpoint = isPending ? '/api/admin/publish' : '/api/admin/unpublish';
    const actionLabel = isPending ? '上架' : '下架';
    
    if (!isPending) {
        if (!confirm(`确定要下架选中的 ${ids.length} 个文档吗？\n（原始文件不会被删除）`)) return;
    }
    
    const btn = document.getElementById('btn-admin-action');
    btn.disabled = true;
    const originalHtml = btn.innerHTML;
    btn.innerHTML = '<i class="ri-loader-4-line spin"></i> 处理中...';
    
    try {
        const res = await fetch(`${API_BASE_URL}${endpoint}`, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-Token': authToken
            },
            body: JSON.stringify({ presentation_ids: ids })
        });
        
        if (res.status === 401) {
            handleAuthError();
            return;
        }
        
        const data = await res.json();
        if (res.ok) {
            showToast(data.message, 'success');
            adminSelectedIds.clear();
            document.getElementById('admin-select-all-checkbox').checked = false;
            loadAdminData();
        } else {
            showToast(data.detail || `${actionLabel}失败`, 'error');
        }
    } catch (e) {
        showToast(`${actionLabel}请求失败`, 'error');
    } finally {
        btn.innerHTML = originalHtml;
        btn.disabled = false;
    }
}

window.runAdminScan = async function() {
    if (!checkAuth()) return;
    const btn = document.getElementById('btn-admin-scan');
    btn.disabled = true;
    const originalHtml = btn.innerHTML;
    btn.innerHTML = '<i class="ri-loader-4-line spin"></i> 启动中...';
    try {
        const res = await fetch(`${API_BASE_URL}/api/admin/scan`, {
            method: 'POST',
            headers: { 'X-Token': authToken }
        });
        const data = await res.json();
        if (res.ok) {
            showToast(data.message, 'success');
            if (currentAdminTab === 'pending') {
                setTimeout(loadAdminData, 3000);
            }
        } else {
            showToast(data.detail || '启动扫描失败', 'error');
        }
    } catch (e) {
        showToast('请求失败', 'error');
    } finally {
        btn.innerHTML = originalHtml;
        btn.disabled = false;
    }
}

// Start
checkAdminStatus();
init();
