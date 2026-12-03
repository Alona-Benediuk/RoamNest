import axiosClient from './axiosClient';

export const getMyReviews = async () => {
    const response = await axiosClient.get('/api/reviews/my/');
    return response.data;
};

export const updateReview = async (id, data) => {
    const response = await axiosClient.patch(`/api/reviews/${id}/`, data);
    return response.data;
};

export const deleteReview = async (id) => {
    await axiosClient.delete(`/api/reviews/${id}/`);
};