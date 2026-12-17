import axiosClient from './axiosClient';

export const getPaymentMethods = async () => {
    const response = await axiosClient.get('/api/payment-methods/');
    return response.data;
};
// нова картка: бекенд імітує перевірку і зберігає лише бренд та останні 4 цифри
export const addPaymentMethod = async (data) => {
    const response = await axiosClient.post('/api/payment-methods/', data);
    return response.data;
};