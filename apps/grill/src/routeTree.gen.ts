/* eslint-disable */

// @ts-nocheck



import { Route as rootRouteImport } from './routes/__root'
import { Route as IndexRouteImport } from './routes/index'
import { Route as ApiV1SplatRouteImport } from './routes/api/v1/$'
import { Route as ApiV1CleanupRouteImport } from './routes/api/v1/cleanup'

const IndexRoute = IndexRouteImport.update({
  id: '/',
  path: '/',
  getParentRoute: () => rootRouteImport,
} as any)
const ApiV1SplatRoute = ApiV1SplatRouteImport.update({
  id: '/api/v1/$',
  path: '/api/v1/$',
  getParentRoute: () => rootRouteImport,
} as any)
const ApiV1CleanupRoute = ApiV1CleanupRouteImport.update({
  id: '/api/v1/cleanup',
  path: '/api/v1/cleanup',
  getParentRoute: () => rootRouteImport,
} as any)

export interface FileRoutesByFullPath {
  '/': typeof IndexRoute
  '/api/v1/$': typeof ApiV1SplatRoute
  '/api/v1/cleanup': typeof ApiV1CleanupRoute
}
export interface FileRoutesByTo {
  '/': typeof IndexRoute
  '/api/v1/$': typeof ApiV1SplatRoute
  '/api/v1/cleanup': typeof ApiV1CleanupRoute
}
export interface FileRoutesById {
  __root__: typeof rootRouteImport
  '/': typeof IndexRoute
  '/api/v1/$': typeof ApiV1SplatRoute
  '/api/v1/cleanup': typeof ApiV1CleanupRoute
}
export interface FileRouteTypes {
  fileRoutesByFullPath: FileRoutesByFullPath
  fullPaths: '/' | '/api/v1/$' | '/api/v1/cleanup'
  fileRoutesByTo: FileRoutesByTo
  to: '/' | '/api/v1/$' | '/api/v1/cleanup'
  id: '__root__' | '/' | '/api/v1/$' | '/api/v1/cleanup'
  fileRoutesById: FileRoutesById
}
export interface RootRouteChildren {
  IndexRoute: typeof IndexRoute
  ApiV1SplatRoute: typeof ApiV1SplatRoute
  ApiV1CleanupRoute: typeof ApiV1CleanupRoute
}

declare module '@tanstack/react-router' {
  interface FileRoutesByPath {
    '/': {
      id: '/'
      path: '/'
      fullPath: '/'
      preLoaderRoute: typeof IndexRouteImport
      parentRoute: typeof rootRouteImport
    }
    '/api/v1/$': {
      id: '/api/v1/$'
      path: '/api/v1/$'
      fullPath: '/api/v1/$'
      preLoaderRoute: typeof ApiV1SplatRouteImport
      parentRoute: typeof rootRouteImport
    }
    '/api/v1/cleanup': {
      id: '/api/v1/cleanup'
      path: '/api/v1/cleanup'
      fullPath: '/api/v1/cleanup'
      preLoaderRoute: typeof ApiV1CleanupRouteImport
      parentRoute: typeof rootRouteImport
    }
  }
}

const rootRouteChildren: RootRouteChildren = {
  IndexRoute: IndexRoute,
  ApiV1SplatRoute: ApiV1SplatRoute,
  ApiV1CleanupRoute: ApiV1CleanupRoute,
}
export const routeTree = rootRouteImport
  ._addFileChildren(rootRouteChildren)
  ._addFileTypes<FileRouteTypes>()

import type { getRouter } from './router.tsx'
import type { startInstance } from './start.ts'
declare module '@tanstack/react-start' {
  interface Register {
    ssr: true
    router: Awaited<ReturnType<typeof getRouter>>
    config: Awaited<ReturnType<typeof startInstance.getOptions>>
  }
}
