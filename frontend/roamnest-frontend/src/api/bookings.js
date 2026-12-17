import axiosClient from './axiosClient';

export const getMyBookings = async () => {
    const { data } = await axiosClient.get('/api/bookings/');
    return Array.isArray(data) ? data : data.results || [];
};

export const createBooking = async (payload) => {
    const { data } = await axiosClient.post('/api/bookings/', payload);
    return data;
};

export const getBookingById = async (id) => {
    const { data } = await axiosClient.get(`/api/bookings/${id}/`);
    return data;
};

export const cancelBooking = async (id) => {
    const { data } = await axiosClient.post(`/api/bookings/${id}/cancel/`);
    return data;
};

export const getOwnerBookings = async () => {
    const { data } = await axiosClient.get('/api/owner/bookings/');
    return Array.isArray(data) ? data : data.results || [];
};

export const updateOwnerBooking = async (id, payload) => {
    const { data } = await axiosClient.patch(`/api/owner/bookings/${id}/`, payload);
    return data;
};