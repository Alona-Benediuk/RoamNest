import axios from 'axios';

const axiosClient = axios.create({
    baseURL: import.meta.env.VITE_API_URL || 'http://127.0.0.1:8000',
    headers: {
        'Content-Type': 'application/json',
    },
});

let isRefreshing = false;
let failedQueue = [];

const processQueue = (error, token = null) => {
    failedQueue.forEach((prom) => {
        if (error) prom.reject(error);
        else prom.resolve(token);
    });
    failedQueue = [];
};

axiosClient.interceptors.request.use(
    (config) => {
        const token = localStorage.getItem('access_token');
        if (token) {
            config.headers.Authorization = `Bearer ${token}`;
        }
        return config;
    },
    (error) => Promise.reject(error)
);

axiosClient.interceptors.response.use(
    (response) => response,
    async (error) => {
        const originalRequest = error.config;
        const status = error.response?.status;
        const url = originalRequest?.url || '';

        // Не пытаемся рефрешить на самих auth-эндпоинтах
        const isAuthEndpoint =
            url.includes('/api/auth/login/') ||
            url.includes('/api/auth/register/') ||
            url.includes('/api/auth/refresh/') ||
            url.includes('/api/auth/logout/');

        if (status === 401 && originalRequest && !originalRequest._retry && !isAuthEndpoint) {
            if (isRefreshing) {
                // Ждём, пока другой запрос уже обновляет токен
                return new Promise((resolve, reject) => {
                    failedQueue.push({ resolve, reject });
                })
                    .then((token) => {
                        originalRequest.headers.Authorization = `Bearer ${token}`;
                        return axiosClient(originalRequest);
                    })
                    .catch((err) => Promise.reject(err));
            }

            originalRequest._retry = true;
            isRefreshing = true;

            try {
                const refreshToken = localStorage.getItem('refresh_token');
                if (!refreshToken) throw new Error('No refresh token');

                // Контракт 3.3: тело { refresh }, ответ только { access }
                const { data } = await axios.post(
                    `${axiosClient.defaults.baseURL}/api/auth/refresh/`,
                    { refresh: refreshToken }
                );

                localStorage.setItem('access_token', data.access);
                axiosClient.defaults.headers.common['Authorization'] = `Bearer ${data.access}`;

                processQueue(null, data.access);
                originalRequest.headers.Authorization = `Bearer ${data.access}`;

                return axiosClient(originalRequest);
            } catch (refreshError) {
                processQueue(refreshError, null);
                localStorage.removeItem('access_token');
                localStorage.removeItem('refresh_token');

                // Как в исходном коде проекта
                if (window.location.pathname !== '/register') {
                    window.location.href = '/register';
                }
                return Promise.reject(refreshError);
            } finally {
                isRefreshing = false;
            }
        }

        return Promise.reject(error);
    }
);

export default axiosClient;