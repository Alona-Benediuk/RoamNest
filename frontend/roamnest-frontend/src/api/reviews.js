import axiosClient from './axiosClient';

export const getPropertyReviews = async (propertyId) => {
    const response = await axiosClient.get('/api/reviews/', { 
        params: { property: propertyId } 
    });
    return response.data;
};