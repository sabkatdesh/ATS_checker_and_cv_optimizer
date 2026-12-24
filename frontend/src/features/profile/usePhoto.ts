import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useServices } from '../../app/context';

export interface Crop { x: number; y: number; w: number; h: number }

export function usePhoto() {
  const { api } = useServices();
  const queries = useQueryClient();
  const photo = useQuery({ queryKey: ['photo'], queryFn: api.getPhoto, staleTime: 5 * 60_000 });
  const refresh = () => queries.invalidateQueries({ queryKey: ['photo'] });
  const upload = useMutation({
    mutationFn: ({ file, crop }: { file: File; crop?: Crop }) => api.uploadPhoto(file, crop),
    onSuccess: refresh,
  });
  const remove = useMutation({ mutationFn: api.deletePhoto, onSuccess: refresh });
  return { photo, upload, remove };
}
