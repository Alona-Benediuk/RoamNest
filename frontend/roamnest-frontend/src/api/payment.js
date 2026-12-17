import axiosClient from './axiosClient';

export const getCards = async () => {
    const { data } = await axiosClient.get('/api/payment-methods/');
    return Array.isArray(data) ? data : data.results || [];
};

export const addCard = async (payload) => {
    const { data } = await axiosClient.post('/api/payment-methods/', payload);
    return data;
};

export const setPrimaryCard = async (cardId) => {
    const { data } = await axiosClient.post(
        `/api/payment-methods/${cardId}/set-default/`
    );
    return data;
};

export const deleteCard = async (cardId) => {
    await axiosClient.delete(`/api/payment-methods/${cardId}/`);
};