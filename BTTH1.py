from datetime import datetime
from typing import Any, Optional, List
from enum import Enum
from fastapi import FastAPI, Depends, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import create_engine, Column, Integer, String, Float
from sqlalchemy.orm import declarative_base, sessionmaker, Session
from sqlalchemy.exc import IntegrityError

DATABASE_URL = "mysql+pymysql://root:password@localhost:3306/ecommerce_db"

engine = create_engine(DATABASE_URL, pool_recycle=3600, pool_pre_ping=True)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


class MenuItem(Base):
    __tablename__ = "menu_items"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    dish_code = Column(String(50), unique=True, nullable=False, index=True)
    dish_name = Column(String(100), nullable=False)
    calorie_count = Column(Integer, nullable=False)
    price = Column(Float, nullable=False)
    status = Column(String(30), default="AVAILABLE", nullable=False)


Base.metadata.create_all(bind=engine)


class StatusEnum(str, Enum):
    AVAILABLE = "AVAILABLE"
    OUT_OF_STOCK = "OUT_OF_STOCK"


class MenuItemCreate(BaseModel):
    dish_code: str = Field(..., min_length=1)
    dish_name: str = Field(..., min_length=1)
    calorie_count: int = Field(..., gt=0)
    price: float = Field(..., gt=0.0)
    status: StatusEnum = StatusEnum.AVAILABLE


class MenuItemUpdate(BaseModel):
    dish_name: Optional[str] = Field(None, min_length=1)
    calorie_count: Optional[int] = Field(None, gt=0)
    price: Optional[float] = Field(None, gt=0.0)
    status: Optional[StatusEnum] = None


class MenuItemResponse(BaseModel):
    id: int
    dish_code: str
    dish_name: str
    calorie_count: int
    price: float
    status: str

    class Config:
        from_attributes = True


def create_unified_response(
    req: Request,
    status_code: int,
    message: str,
    data: Any = None,
    error: Optional[str] = None,
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={
            "statusCode": status_code,
            "message": message,
            "error": error,
            "data": data,
            "path": req.url.path,
            "timestamp": datetime.utcnow().isoformat() + "Z",
        },
    )


app = FastAPI()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    return create_unified_response(
        req=request,
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        message="Dữ liệu đầu vào không hợp lệ",
        error="Unprocessable Entity",
        data=None,
    )


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    error_mapping = {404: "Not Found", 400: "Bad Request", 409: "Conflict"}
    error_type = error_mapping.get(exc.status_code, "Internal Server Error")

    return create_unified_response(
        req=request,
        status_code=exc.status_code,
        message=exc.detail,
        error=error_type,
        data=None,
    )


@app.post("/menu-items", status_code=status.HTTP_201_CREATED)
def create_menu_item(
    request: Request, item_in: MenuItemCreate, db: Session = Depends(get_db)
):
    existing_item = (
        db.query(MenuItem).filter(MenuItem.dish_code == item_in.dish_code).first()
    )
    if existing_item:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Dish code already exists",
        )

    new_item = MenuItem(
        dish_code=item_in.dish_code,
        dish_name=item_in.dish_name,
        calorie_count=item_in.calorie_count,
        price=item_in.price,
        status=item_in.status.value,
    )

    try:
        db.add(new_item)
        db.commit()
        db.refresh(new_item)
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Lỗi xung đột dữ liệu hệ thống",
        )
    except Exception:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Lỗi hệ thống trong quá trình lưu cơ sở dữ liệu",
        )

    return create_unified_response(
        req=request,
        status_code=status.HTTP_201_CREATED,
        message="Thêm món ăn mới thành công",
        data=MenuItemResponse.from_orm(new_item).model_dump(),
    )


@app.get("/menu-items", status_code=status.HTTP_200_OK)
def get_all_menu_items(request: Request, db: Session = Depends(get_db)):
    items = db.query(MenuItem).all()
    data_list = [MenuItemResponse.from_orm(item).model_dump() for item in items]

    return create_unified_response(
        req=request,
        status_code=status.HTTP_200_OK,
        message="Lấy danh sách thành công",
        data=data_list,
    )


@app.get("/menu-items/{item_id}", status_code=status.HTTP_200_OK)
def get_menu_item_detail(
    request: Request, item_id: int, db: Session = Depends(get_db)
):
    item = db.query(MenuItem).filter(MenuItem.id == item_id).first()
    if not item:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Menu item not found"
        )

    return create_unified_response(
        req=request,
        status_code=status.HTTP_200_OK,
        message="Lấy thông tin món ăn thành công",
        data=MenuItemResponse.from_orm(item).model_dump(),
    )


@app.put("/menu-items/{item_id}", status_code=status.HTTP_200_OK)
def update_menu_item(
    request: Request,
    item_id: int,
    item_update: MenuItemUpdate,
    db: Session = Depends(get_db),
):
    item = db.query(MenuItem).filter(MenuItem.id == item_id).first()
    if not item:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Menu item not found"
        )

    update_data = item_update.model_dump(exclude_unset=True)
    for key, value in update_data.items():
        if key == "status" and value is not None:
            setattr(item, key, value.value)
        else:
            setattr(item, key, value)

    try:
        db.commit()
        db.refresh(item)
    except Exception:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Lỗi hệ thống trong quá trình cập nhật cơ sở dữ liệu",
        )

    return create_unified_response(
        req=request,
        status_code=status.HTTP_200_OK,
        message="Cập nhật món ăn thành công",
        data=MenuItemResponse.from_orm(item).model_dump(),
    )


@app.delete("/menu-items/{item_id}", status_code=status.HTTP_200_OK)
def delete_menu_item(
    request: Request, item_id: int, db: Session = Depends(get_db)
):
    item = db.query(MenuItem).filter(MenuItem.id == item_id).first()
    if not item:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Menu item not found"
        )

    try:
        db.delete(item)
        db.commit()
    except Exception:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Lỗi hệ thống trong quá trình xóa cơ sở dữ liệu",
        )

    return create_unified_response(
        req=request,
        status_code=status.HTTP_200_OK,
        message="Xóa món ăn thành công",
        data=None,
    )