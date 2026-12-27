"""维修工作台接口；新能力不改变原诊断和工单接口。"""

from datetime import timezone
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator

from ebike_ai.services.workshop import WorkshopError, WorkshopService


class Input(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True, allow_inf_nan=False)


class MeasurementInput(Input):
    request_id: UUID
    target_label: str = Field(min_length=1, max_length=100)
    metric_code: Literal['VOLTAGE', 'CURRENT', 'RESISTANCE']
    measurement_value: Decimal = Field(max_digits=18, decimal_places=6)
    unit_code: Literal['V', 'A', 'OHM']
    condition_note: str | None = Field(default=None, max_length=500)
    source_type: Literal['MANUAL_INSTRUMENT', 'ESP32', 'SIMULATOR', 'IMPORTED_RECORD', 'OTHER']
    event_at: AwareDatetime | None = None

    @field_validator('measurement_value', mode='before')
    @classmethod
    def numeric_value(cls, value):
        if isinstance(value, bool):
            raise ValueError('测量值不能是布尔值')
        return value

    @field_validator('event_at', mode='before')
    @classmethod
    def explicit_time(cls, value):
        if value is not None and not isinstance(value, str):
            raise ValueError('测量时间须为带时区的 ISO 8601 文本')
        return value

    @model_validator(mode='after')
    def consistent_units(self):
        if self.unit_code != {'VOLTAGE': 'V', 'CURRENT': 'A', 'RESISTANCE': 'OHM'}[self.metric_code]:
            raise ValueError('测量项目与单位不匹配')
        if self.event_at is not None and self.event_at.astimezone(timezone.utc).year < 1000:
            raise ValueError('时间超出数据库范围')
        return self


class DiagnosisInput(Input):
    request_id: UUID
    measurement_ids: list[Annotated[int, Field(strict=True, gt=0, le=2**64-1)]] = Field(max_length=100)

    @field_validator('measurement_ids')
    @classmethod
    def unique_ids(cls, values):
        if len(set(values)) != len(values):
            raise ValueError('不能重复选择同一测量')
        return values


class ReviewInput(Input):
    decision: Literal['ACCEPTED', 'CORRECTED', 'REJECTED']
    review_note: str | None = Field(default=None, max_length=2000)
    replacement_text: str | None = Field(default=None, max_length=5000)

    @model_validator(mode='after')
    def required_review(self):
        if self.decision != 'ACCEPTED' and not self.review_note:
            raise ValueError('修正或驳回需要理由')
        if self.decision == 'CORRECTED' and not self.replacement_text:
            raise ValueError('修正需要维修师结论')
        if self.decision != 'CORRECTED' and self.replacement_text is not None:
            raise ValueError('只有修正可以填写替代结论')
        return self


def get_workshop_service():
    return WorkshopService()


Service = Annotated[WorkshopService, Depends(get_workshop_service)]
Identifier = Annotated[int, Path(gt=0, le=2**64-1)]
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0, le=100000)]
router = APIRouter(tags=['维修工作台'])


def invoke(operation, *args):
    try:
        return operation(*args)
    except WorkshopError as exc:
        raise HTTPException(exc.status, detail={'code': exc.code, 'message': exc.message}) from None
    except Exception:
        raise HTTPException(500, detail={'code': 'INTERNAL_ERROR', 'message': '工作台服务异常'}) from None


@router.get('/vehicles')
def vehicles(service: Service, limit: Limit = 100, offset: Offset = 0):
    return {'items': invoke(service.list_vehicles, limit, offset)}


@router.get('/work-orders')
def orders(service: Service, limit: Limit = 20, offset: Offset = 0):
    return {'items': invoke(service.list_orders, limit, offset), 'limit': limit, 'offset': offset}


@router.get('/work-orders/{order_id}/measurements')
def measurements(order_id: Identifier, service: Service):
    return {'items': invoke(service.measurements, order_id)}


@router.post('/work-orders/{order_id}/measurements', status_code=201)
def add_measurement(order_id: Identifier, request: MeasurementInput, service: Service):
    data = request.model_dump()
    data['request_id'] = str(request.request_id)
    if request.event_at is not None:
        data['event_at'] = request.event_at.astimezone(timezone.utc).replace(tzinfo=None)
    return invoke(service.add_measurement, order_id, data)


@router.get('/work-orders/{order_id}/diagnoses')
def diagnoses(order_id: Identifier, service: Service):
    return {'items': invoke(service.diagnoses, order_id)}


@router.post('/work-orders/{order_id}/diagnoses', status_code=201)
def diagnose(order_id: Identifier, request: DiagnosisInput, service: Service):
    return invoke(service.diagnose, order_id, str(request.request_id), request.measurement_ids)


@router.put('/work-orders/{order_id}/diagnoses/{diagnosis_id}/review')
def review(order_id: Identifier, diagnosis_id: Identifier, request: ReviewInput, service: Service):
    return invoke(service.review, order_id, diagnosis_id, request.model_dump())
