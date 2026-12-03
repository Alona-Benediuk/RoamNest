import axiosClient from './axiosClient';

export const getOwnerPayouts = async () => {
    const response = await axiosClient.get('/api/owner/finance/payouts/');
    return response.data;
};