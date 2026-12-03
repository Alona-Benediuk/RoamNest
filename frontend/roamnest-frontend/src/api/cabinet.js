import axiosClient from './axiosClient';

export const getPaymentMethods = async () => {
    const response = await axiosClient.get('/api/payment-methods/');
    return response.data;
};